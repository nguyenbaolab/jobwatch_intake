"""Layer: application.
Role: Make, store, and load the letter and CV advice for one application. Also the interface a later
export step uses (LoadTailored), which works with or without the API.
Depends on: domain and the ports.

The stored record holds the plan: ids, skill names, and the paragraphs the model wrote. The letter is
rebuilt and checked against the CV every time, and a record made from an older CV or posting is not
used.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from jobwatch_intake.application.ports import (
    ApplicationRepository,
    Clock,
    JobRepository,
    ProfileRepository,
    ReviewRepository,
)
from jobwatch_intake.application.review_packet import ReviewPacket
from jobwatch_intake.domain import fingerprint
from jobwatch_intake.domain.application import APPLICATION_ID_PATTERN, ApplicationStatus
from jobwatch_intake.domain.job_posting import NOT_ENOUGH_FOR_DOCUMENTS, JobPosting
from jobwatch_intake.domain.letter import CoverLetter, declared_wanted_skills
from jobwatch_intake.domain.profile import CvSection, Profile
from jobwatch_intake.domain.scoring import Extraction
from jobwatch_intake.domain.tailoring import (
    InvalidPlan,
    Tailored,
    TailorPlan,
    build_tailored,
)

SOURCE_CODE = "code"
SOURCE_API = "claude"


class TailoringRefused(Exception):
    """No letter can be made for this application now. The message says why."""


class UnreadableTailoring(Exception):
    """A stored record is damaged."""


@dataclass(frozen=True)
class TailorRequest:
    """Everything a tailor is given. Only what is here can leave the computer."""

    job: JobPosting
    extraction: Extraction
    sections: tuple[CvSection, ...]
    # Skills on the profile that the posting also names: the only ones that may be emphasized.
    skills: tuple[str, ...]


@dataclass(frozen=True)
class TailorReply:
    plan: TailorPlan
    model: str


class CvTailor(Protocol):
    def choose(self, request: TailorRequest) -> TailorReply:
        """Raise LlmError when there is no usable answer, BudgetExceeded when over the cap."""


@dataclass(frozen=True)
class TailoringRecord:
    application_id: str
    job_id: str
    plan: TailorPlan
    model: str
    created_at: datetime
    job_fingerprint: str
    profile_fingerprint: str


class TailoringRepository(Protocol):
    def get(self, application_id: str) -> TailoringRecord | None:
        """Raise UnreadableTailoring for a damaged record."""

    def save(self, record: TailoringRecord) -> None:
        """Replace the record of this application."""


@dataclass(frozen=True)
class TailoredSection:
    """One CV section, unchanged, with the lines to put first marked."""

    id: str
    kind: str
    title: str
    text: str
    lead_lines: tuple[str, ...] = ()


@dataclass(frozen=True)
class TailoredView:
    """What the screen shows and an export step starts from. source is "code" or "claude"."""

    application_id: str
    job: JobPosting
    profile: Profile
    source: str
    letter: CoverLetter
    # Every section of the CV, in the order to show them.
    sections: tuple[TailoredSection, ...]
    skills: tuple[str, ...]
    # Not empty: the posting or the CV changed since the review; do not export, prepare again.
    outdated: tuple[str, ...] = ()
    # A record from the API exists but was made from an older CV or posting, or cannot be read.
    api_result_ignored: bool = False
    model: str = ""
    # True when the letter is Claude's paragraphs; False when it is CV lines copied by code.
    written: bool = False
    # With source "claude": why Claude's paragraphs were not used.
    rejected: tuple[str, ...] = ()


def _sections(
    profile: Profile, order: tuple[str, ...], built: Tailored | None
) -> tuple[TailoredSection, ...]:
    found = []
    for section_id in order:
        section = profile.section(section_id)
        lead = () if built is None else tuple(
            unit.text for unit in built.lead_units if unit.section_id == section_id
        )
        found.append(
            TailoredSection(section.id, section.kind.value, section.title, section.text, lead)
        )
    return tuple(found)


def _review(
    reviews: ReviewRepository, jobs: JobRepository, application_id: str
) -> tuple[ReviewPacket, JobPosting]:
    if APPLICATION_ID_PATTERN.fullmatch(application_id) is None:
        raise TailoringRefused("unknown application")
    packet = reviews.get(application_id)
    job = None if packet is None else jobs.get(packet.job_id)
    if packet is None or job is None:
        raise TailoringRefused("no review with a saved posting exists; prepare the review first")
    if job.summary_only:
        raise TailoringRefused(NOT_ENOUGH_FOR_DOCUMENTS)
    return packet, job


class TailorDocuments:
    """Ask the tailor for a plan, check it, and keep it. Nothing is kept when the check fails."""

    def __init__(
        self,
        reviews: ReviewRepository,
        jobs: JobRepository,
        profiles: ProfileRepository,
        applications: ApplicationRepository,
        records: TailoringRepository,
        tailor: CvTailor,
        clock: Clock,
    ):
        self._reviews = reviews
        self._jobs = jobs
        self._profiles = profiles
        self._applications = applications
        self._records = records
        self._tailor = tailor
        self._clock = clock

    def execute(self, application_id: str) -> TailoringRecord:
        packet, job = _review(self._reviews, self._jobs, application_id)
        application = self._applications.get(application_id)
        if application is None or application.status != ApplicationStatus.draft:
            raise TailoringRefused("only a draft application can be worked on")
        profile = self._profiles.load()
        changed = packet.changed_inputs(job, profile)
        if changed:
            raise TailoringRefused(
                f"{' and '.join(changed)} changed since this review; prepare the review again"
            )
        reply = self._tailor.choose(
            TailorRequest(
                job=job,
                extraction=packet.extraction,
                sections=profile.sections,
                skills=declared_wanted_skills(profile, packet.extraction),
            )
        )
        # Checked before it is kept: a plan that points outside the CV is refused whole.
        build_tailored(job, profile, packet.extraction, reply.plan)
        record = TailoringRecord(
            application_id=application_id,
            job_id=job.id,
            plan=reply.plan,
            model=reply.model,
            created_at=self._clock.now(),
            job_fingerprint=fingerprint.of_job(job),
            profile_fingerprint=fingerprint.of_profile(profile),
        )
        self._records.save(record)
        return record


class LoadTailored:
    """The letter and CV order for one application: the API result when current, else code's."""

    def __init__(
        self,
        reviews: ReviewRepository,
        jobs: JobRepository,
        profiles: ProfileRepository,
        records: TailoringRepository,
    ):
        self._reviews = reviews
        self._jobs = jobs
        self._profiles = profiles
        self._records = records

    def execute(self, application_id: str) -> TailoredView:
        packet, job = _review(self._reviews, self._jobs, application_id)
        profile = self._profiles.load()
        outdated = packet.changed_inputs(job, profile)
        ignored = False
        try:
            record = self._records.get(application_id)
        except UnreadableTailoring:
            record, ignored = None, True
        if record is not None and not outdated:
            current = (
                record.job_id == job.id
                and record.job_fingerprint == fingerprint.of_job(job)
                and record.profile_fingerprint == fingerprint.of_profile(profile)
            )
            try:
                built = (
                    build_tailored(job, profile, packet.extraction, record.plan)
                    if current
                    else None
                )
            except InvalidPlan:
                built = None
            if built is not None:
                return TailoredView(
                    application_id=application_id,
                    job=job,
                    profile=profile,
                    source=SOURCE_API,
                    letter=built.letter,
                    sections=_sections(profile, built.section_order, built),
                    skills=built.skills,
                    model=record.model,
                    written=built.written,
                    rejected=built.rejected,
                )
        ignored = ignored or record is not None
        present = {section.id for section in profile.sections}
        order = tuple(item for item in packet.letter.section_ids if item in present)
        order += tuple(section.id for section in profile.sections if section.id not in order)
        return TailoredView(
            application_id=application_id,
            job=job,
            profile=profile,
            source=SOURCE_CODE,
            letter=packet.letter,
            sections=_sections(profile, order, None),
            skills=declared_wanted_skills(profile, packet.extraction),
            outdated=outdated,
            api_result_ignored=ignored,
        )
