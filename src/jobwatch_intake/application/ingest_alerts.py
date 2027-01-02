"""Layer: application.
Role: Turn job-alert emails into saved postings. Complete ones go through SaveJob. One with a title
and a company but no description is saved as a summary posting. The rest become draft files that say
what is missing, for the person to finish. Nothing is filled in by guessing.
Depends on: the standard library, domain, and application.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Callable, Iterable, Literal, Optional, Protocol, Sequence

from jobwatch_intake.application.ports import JobRepository
from jobwatch_intake.application.save_job import SaveJob, SaveJobCommand
from jobwatch_intake.domain.job_posting import (
    MIN_TEXT_CHARS,
    InvalidJobPosting,
    Language,
    make_job_id,
)

SOURCE = "email"


class MailError(Exception):
    """The mailbox cannot be read, or its settings are missing. The message holds no password."""


@dataclass(frozen=True)
class RawMail:
    label: str
    data: bytes
    # Names the message for counting when data is not its content. Empty means data does.
    key: str = ""


@dataclass(frozen=True)
class AlertPosting:
    """One posting as the email states it. None means the email does not say."""

    title: Optional[str]
    company: Optional[str]
    location: Optional[str]
    url: Optional[str]
    language: Optional[str]
    deadline: Optional[date]
    # The words of the email about this posting, unchanged.
    text: str
    # Characters that describe the job, not counting the title, company, and link lines.
    description_chars: int
    salary: Optional[str] = None
    skills: tuple[str, ...] = ()


@dataclass(frozen=True)
class ParsedMail:
    postings: tuple[AlertPosting, ...]
    # Blocks with a link that did not match a known layout.
    unrecognized: int = 0


class MailSource(Protocol):
    def fetch(self) -> Iterable[RawMail]:
        """The messages to read. It changes nothing in the mailbox. Raise MailError."""


class AlertParser(Protocol):
    def parse(self, mail: RawMail) -> ParsedMail:
        """The postings one message lists. Raise MailError when it cannot be read at all."""


class IncompleteStore(Protocol):
    def add(self, job_id: str, posting: AlertPosting, missing: Sequence[str]) -> tuple[str, bool]:
        """Keep a draft for the person to finish. Return its path and whether it is new.

        An existing draft is left alone, because the person may have edited it.
        """


Status = Literal[
    "saved", "summary", "already_saved", "look_alike", "incomplete", "incomplete_kept"
]


@dataclass(frozen=True)
class PostingOutcome:
    status: Status
    job_id: str
    title: Optional[str]
    company: Optional[str]
    # Everything the email did not say, required or not.
    missing: tuple[str, ...]
    # The draft path, or the id of the posting this one looks like.
    detail: str = ""


@dataclass(frozen=True)
class MailOutcome:
    label: str
    postings: tuple[PostingOutcome, ...] = ()
    unrecognized: int = 0
    error: str = ""


def _missing(posting: AlertPosting) -> tuple[list[str], list[str], bool]:
    """(what stops saving, what is only noted, whether it can only be a summary posting)."""
    summary = posting.description_chars < MIN_TEXT_CHARS
    required = [("title", posting.title), ("company", posting.company)]
    if not summary:
        required.append(("language", posting.language))
    blocking = [name for name, value in required if not value]
    optional = [
        ("location", posting.location),
        ("link", posting.url),
        ("deadline", posting.deadline),
    ]
    noted = [name for name, value in optional if not value]
    if summary:
        noted.insert(
            0,
            f"posting text (the email describes it in {posting.description_chars} characters, "
            f"{MIN_TEXT_CHARS} are needed)",
        )
    return blocking, noted, summary


def _look_alike_key(title: str, company: str, location: Optional[str]) -> tuple[str, str, str]:
    return tuple(" ".join((part or "").casefold().split()) for part in (company, title, location))


class IngestAlerts:
    def __init__(
        self,
        parser: AlertParser,
        jobs: JobRepository,
        save_job: SaveJob,
        incomplete: IncompleteStore,
    ):
        self._parser = parser
        self._jobs = jobs
        self._save_job = save_job
        self._incomplete = incomplete

    def execute(
        self,
        source: MailSource,
        *,
        dry_run: bool = False,
        keep_look_alikes: bool = False,
        on_message: Callable[[RawMail, MailOutcome], None] | None = None,
    ) -> tuple[MailOutcome, ...]:
        """One outcome per message, also given to on_message at once. A dry run writes nothing."""
        seen_ids: set[str] = set()
        alike = {
            _look_alike_key(job.title, job.company, job.location): job.id
            for job in self._jobs.list_all()
        }
        results: list[MailOutcome] = []
        for mail in source.fetch():
            try:
                parsed = self._parser.parse(mail)
            except MailError as exc:
                result = MailOutcome(mail.label, error=str(exc))
            else:
                outcomes = tuple(
                    self._one(posting, seen_ids, alike, dry_run, keep_look_alikes)
                    for posting in parsed.postings
                )
                result = MailOutcome(mail.label, outcomes, parsed.unrecognized)
            results.append(result)
            if on_message is not None:
                on_message(mail, result)
        return tuple(results)

    def _one(
        self,
        posting: AlertPosting,
        seen_ids: set[str],
        alike: dict[tuple[str, str, str], str],
        dry_run: bool,
        keep_look_alikes: bool,
    ) -> PostingOutcome:
        job_id = make_job_id(
            posting.url, posting.company or "", posting.title or "", posting.text
        )
        blocking, noted, summary = _missing(posting)

        def outcome(status: Status, missing: Sequence[str], detail: str = "") -> PostingOutcome:
            return PostingOutcome(
                status, job_id, posting.title, posting.company, tuple(missing), detail
            )

        if job_id in seen_ids or self._jobs.exists(job_id):
            return outcome("already_saved", noted)
        seen_ids.add(job_id)

        key = None
        if posting.title and posting.company:
            key = _look_alike_key(posting.title, posting.company, posting.location)
            if key in alike and not keep_look_alikes:
                return outcome("look_alike", noted, alike[key])

        if not blocking:
            command = SaveJobCommand(
                source=SOURCE,
                url=posting.url,
                language=posting.language or Language.unknown.value,
                title=posting.title,
                company=posting.company,
                location=posting.location,
                # The date of the email is not the date the posting was published.
                published_at=None,
                deadline=posting.deadline,
                text=posting.text,
                summary_only=summary,
                salary=posting.salary,
                skills=posting.skills,
            )
            try:
                if not dry_run:
                    self._save_job.execute(command)
            except InvalidJobPosting as exc:
                blocking = [f"{field} ({reason})" for field, reason in exc.errors]
            else:
                alike[key] = job_id
                return outcome("summary" if summary else "saved", noted)

        missing = blocking + noted
        if dry_run:
            return outcome("incomplete", missing)
        path, new = self._incomplete.add(job_id, posting, missing)
        return outcome("incomplete" if new else "incomplete_kept", missing, path)
