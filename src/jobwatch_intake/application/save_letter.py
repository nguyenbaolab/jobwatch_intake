"""Layer: application.
Role: Store a letter draft, or a caller's text draft, internally. Saving never sends it.
Depends on: domain and the ports.
"""

from __future__ import annotations

from dataclasses import dataclass

from jobwatch_intake.application.audit import LOCAL_ACTOR, SAVE_DRAFT, AuditEntry, AuditLog
from jobwatch_intake.application.idempotency import replay_or_run
from jobwatch_intake.application.ports import (
    ApplicationRepository,
    Clock,
    DraftRepository,
    IdempotencyStore,
    JobRepository,
    LetterDraft,
    ProfileRepository,
    TextDraft,
    UnreadableProfile,
)
from jobwatch_intake.application.tracker import JobNotFound, OpenApplication
from jobwatch_intake.domain.application import ApplicationStatus
from jobwatch_intake.domain.job_posting import (
    JOB_ID_PATTERN,
    NOT_ENOUGH_FOR_DOCUMENTS,
    JobPosting,
)
from jobwatch_intake.domain.letter import CoverLetter
from jobwatch_intake.domain.profile import InvalidProfile
from jobwatch_intake.domain.skill_guard import unsupported_skills

MAX_DRAFT_CHARS = 10_000


class InvalidTextDraft(Exception):
    """The draft text is empty or too long."""


class DraftRefused(Exception):
    """The application is no longer a draft, so its draft is not changed."""


class UnsupportedSkills(DraftRefused):
    """The draft claims skills the profile does not list."""

    def __init__(self, skills: tuple[str, ...]):
        self.skills = skills
        super().__init__(
            f"the draft claims skills that are not on your profile: {', '.join(skills)}. "
            "Take them out, or add them to the profile if they are true"
        )


def draft_id_for(application_id: str) -> str:
    return "draft-" + application_id.removeprefix("app-")


class SaveLetter:
    def __init__(self, drafts: DraftRepository, clock: Clock):
        self._drafts = drafts
        self._clock = clock

    def execute(self, job_id: str, application_id: str, letter: CoverLetter) -> LetterDraft:
        stored = LetterDraft(
            id=draft_id_for(application_id),
            job_id=job_id,
            application_id=application_id,
            letter=letter,
            saved_at=self._clock.now(),
            status="draft",
        )
        self._drafts.save(stored)
        return stored


def text_draft_id_for(application_id: str) -> str:
    """A separate id, so a text draft never overwrites the letter code assembled."""
    return draft_id_for(application_id) + "-text"


@dataclass(frozen=True)
class SavedTextDraft:
    draft_id: str
    application_id: str
    status: str
    saved_at: str
    replayed: bool = False


class SaveTextDraft:
    """Save free text for a posting's application, once per idempotency key.

    A later save with a new key replaces the earlier text draft of that application.
    """

    def __init__(
        self,
        jobs: JobRepository,
        applications: ApplicationRepository,
        drafts: DraftRepository,
        idempotency: IdempotencyStore,
        clock: Clock,
        audit: AuditLog,
        profiles: ProfileRepository,
        actor: str = LOCAL_ACTOR,
    ):
        self._jobs = jobs
        self._applications = applications
        self._drafts = drafts
        self._idempotency = idempotency
        self._clock = clock
        self._audit = audit
        self._profiles = profiles
        self._actor = actor

    def execute(self, job_id: str, text: str, idempotency_key: str) -> SavedTextDraft:
        if not text.strip():
            raise InvalidTextDraft("draft_text is empty")
        if len(text) > MAX_DRAFT_CHARS:
            raise InvalidTextDraft(f"draft_text is longer than {MAX_DRAFT_CHARS} characters")
        ran = False

        def run() -> dict[str, str]:
            nonlocal ran
            ran = True
            # The pattern check keeps a made-up id from naming a file outside the job store.
            if JOB_ID_PATTERN.fullmatch(job_id) is None:
                raise JobNotFound(f"job {job_id} does not exist")
            job = self._jobs.get(job_id)
            if job is not None:
                if job.summary_only:
                    raise DraftRefused(NOT_ENOUGH_FOR_DOCUMENTS)
                self._refuse_made_up_skills(job, text)
            opened = OpenApplication(
                self._applications, self._jobs, self._clock, self._audit, self._actor
            ).execute(job_id)
            if opened.status != ApplicationStatus.draft.value:
                raise DraftRefused(
                    f"the application is already {opened.status}; a draft can only be saved "
                    "while it is draft"
                )
            now = self._clock.now()
            draft = TextDraft(
                id=text_draft_id_for(opened.application_id),
                job_id=job_id,
                application_id=opened.application_id,
                text=text,
                saved_at=now,
            )
            self._drafts.save_text(draft)
            self._audit.append(
                AuditEntry(
                    actor=self._actor,
                    at=now,
                    application_id=draft.application_id,
                    from_status=opened.status,
                    to_status=opened.status,
                    action=SAVE_DRAFT,
                )
            )
            return {
                "draft_id": draft.id,
                "application_id": draft.application_id,
                "status": draft.status,
                "saved_at": draft.saved_at.isoformat(),
            }

        payload = {"action": "save_draft", "job_id": job_id, "draft_text": text}
        result = replay_or_run(self._idempotency, idempotency_key, payload, run)
        return SavedTextDraft(replayed=not ran, **result)

    def _refuse_made_up_skills(self, job: JobPosting, text: str) -> None:
        try:
            skills = self._profiles.load().skills
        except (UnreadableProfile, InvalidProfile):
            # Without a profile no skill can be shown to be true.
            skills = ()
        claimed = unsupported_skills(text, skills, job.title, job.company)
        if claimed:
            raise UnsupportedSkills(claimed)
