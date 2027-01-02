"""Layer: application.
Role: Load a review packet and any text draft saved beside it, record that a person opened it, and submit only after that view.
Depends on: domain and the ports.
"""

from __future__ import annotations

from dataclasses import dataclass

from jobwatch_intake.application.audit import AuditLog
from jobwatch_intake.application.ports import (
    ApplicationRepository,
    Clock,
    DraftRepository,
    IdempotencyStore,
    JobRepository,
    ProfileRepository,
    ReviewRepository,
    TextDraft,
    UnreadableApplication,
    UnreadableDraft,
    UnreadableJob,
    UnreadableProfile,
)
from jobwatch_intake.application.review_packet import (
    INTENDED_ACTION,
    LETTER_LIMITATION,
    ReviewPacket,
)
from jobwatch_intake.application.save_letter import text_draft_id_for
from jobwatch_intake.application.tracker import (
    ApplicationNotFound,
    ApproveSubmit,
    TrackerResult,
)
from jobwatch_intake.domain.application import Application, ApplicationStatus
from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.letter import InvalidLetter, compose_letter
from jobwatch_intake.domain.profile import InvalidProfile, Profile


class ReviewNotFound(Exception):
    """No review packet exists for this application."""


class ReviewNotShown(Exception):
    """The submit button cannot run before the review screen was shown for this application."""


class ReviewRefused(Exception):
    """The review action is not allowed in the current application state."""


class ReviewOutdated(Exception):
    """The posting or the profile changed after the review was prepared."""

    def __init__(self, changed: tuple[str, ...]):
        self.changed = changed
        super().__init__(
            f"{' and '.join(changed)} changed since this review was prepared; prepare the review again"
        )


@dataclass(frozen=True)
class ReviewView:
    packet: ReviewPacket
    job: JobPosting
    profile: Profile
    application: Application
    intended_action: str = INTENDED_ACTION
    limitation: str = LETTER_LIMITATION
    # Text a caller saved through jobwatch_save_draft. It is not part of the reviewed letter.
    text_draft: TextDraft | None = None
    text_draft_unreadable: bool = False

    @property
    def changed(self) -> tuple[str, ...]:
        """Empty while the posting and the profile are still what was reviewed."""
        return self.packet.changed_inputs(self.job, self.profile)

    @property
    def can_submit(self) -> bool:
        return (
            self.packet.shown
            and self.application.status.value == "draft"
            and self.packet.disregarded_at is None
            and not self.changed
        )


# What can be wrong with the files behind one review.
_BROKEN = (
    ReviewNotFound,
    UnreadableApplication,
    UnreadableJob,
    UnreadableProfile,
    InvalidProfile,
)


@dataclass(frozen=True)
class BrokenReview:
    """A readable packet whose posting, profile, or application is damaged or missing."""

    application_id: str
    reason: str


@dataclass(frozen=True)
class OutdatedReview:
    """A stored packet that cannot be shown, with the application status when known."""

    application_id: str
    status: str


class LoadReview:
    def __init__(
        self,
        reviews: ReviewRepository,
        jobs: JobRepository,
        profiles: ProfileRepository,
        applications: ApplicationRepository,
        drafts: DraftRepository | None = None,
    ):
        self._reviews = reviews
        self._jobs = jobs
        self._profiles = profiles
        self._applications = applications
        self._drafts = drafts

    def execute(self, application_id: str) -> ReviewView:
        packet = self._reviews.get(application_id)
        if packet is None:
            raise ReviewNotFound(f"review {application_id} does not exist")
        job = self._jobs.get(packet.job_id)
        application = self._applications.get(application_id)
        if job is None or application is None:
            raise ReviewNotFound(f"review {application_id} is missing its job or application")
        text_draft = None
        unreadable = False
        if self._drafts is not None:
            try:
                text_draft = self._drafts.get_text(text_draft_id_for(application.id))
            except UnreadableDraft:
                unreadable = True
        return ReviewView(
            packet=packet,
            job=job,
            profile=self._profiles.load(),
            application=application,
            text_draft=text_draft,
            text_draft_unreadable=unreadable,
        )

    def list_all(self) -> tuple[ReviewView, ...]:
        """Every review that can be shown. list_broken names the others."""
        return self._load_all()[0]

    def list_broken(self) -> tuple[BrokenReview, ...]:
        return self._load_all()[1]

    def _load_all(self) -> tuple[tuple[ReviewView, ...], tuple[BrokenReview, ...]]:
        views: list[ReviewView] = []
        broken: list[BrokenReview] = []
        for packet in self._reviews.list_all():
            try:
                views.append(self.execute(packet.application_id))
            except _BROKEN as exc:
                broken.append(BrokenReview(packet.application_id, str(exc)))
        return tuple(views), tuple(broken)

    def list_outdated(self) -> tuple[OutdatedReview, ...]:
        found: list[OutdatedReview] = []
        for application_id in self._reviews.list_unreadable():
            try:
                application = self._applications.get(application_id)
            except UnreadableApplication:
                application = None
            status = "unknown" if application is None else application.status.value
            found.append(OutdatedReview(application_id, status))
        return tuple(found)


class MarkReviewShown:
    def __init__(self, reviews: ReviewRepository, clock: Clock):
        self._reviews = reviews
        self._clock = clock

    def execute(self, application_id: str) -> ReviewPacket:
        packet = self._reviews.get(application_id)
        if packet is None:
            raise ReviewNotFound(f"review {application_id} does not exist")
        updated = packet.mark_shown(self._clock.now())
        if updated is not packet:
            self._reviews.save(updated)
        return updated


class DisregardReview:
    """Record that the person chose not to use the draft. Status stays draft."""

    def __init__(
        self,
        reviews: ReviewRepository,
        clock: Clock,
        applications: ApplicationRepository | None = None,
    ):
        self._reviews = reviews
        self._clock = clock
        self._applications = applications

    def execute(self, application_id: str) -> ReviewPacket:
        packet = self._reviews.get(application_id)
        if packet is None:
            raise ReviewNotFound(f"review {application_id} does not exist")
        if not packet.shown:
            raise ReviewNotShown(
                "the review screen must be shown before the draft can be disregarded"
            )
        if self._applications is not None:
            application = self._applications.get(application_id)
            if application is None:
                raise ReviewNotFound(f"review {application_id} is missing its application")
            if application.status != ApplicationStatus.draft:
                raise ReviewRefused(
                    "a submitted application cannot be disregarded from the review screen"
                )
        updated = packet.mark_disregarded(self._clock.now())
        self._reviews.save(updated)
        return updated


class ApproveFromReview:
    """The only application path the review button uses to set submitted."""

    def __init__(
        self,
        reviews: ReviewRepository,
        applications: ApplicationRepository,
        idempotency: IdempotencyStore,
        clock: Clock,
        jobs: JobRepository,
        profiles: ProfileRepository,
        audit: AuditLog | None = None,
    ):
        self._reviews = reviews
        self._applications = applications
        self._jobs = jobs
        self._profiles = profiles
        self._approve = ApproveSubmit(applications, idempotency, clock, audit)

    def execute(self, application_id: str, idempotency_key: str) -> TrackerResult:
        packet = self._reviews.get(application_id)
        if packet is None:
            raise ReviewNotFound(f"review {application_id} does not exist")
        if not packet.shown:
            raise ReviewNotShown(
                "submitted can only be set after the review screen was shown for this application"
            )
        if packet.disregarded_at is not None:
            raise ReviewNotShown(
                "this draft was disregarded; prepare a new review before marking submitted"
            )
        application = self._applications.get(application_id)
        if application is None:
            raise ApplicationNotFound(f"application {application_id} does not exist")
        job = self._jobs.get(packet.job_id)
        if job is None:
            raise ReviewNotFound(f"review {application_id} is missing its job")
        # The letter is a pure function of the posting, the profile, and the requirements,
        # so it must still be rebuilt exactly.
        profile = self._profiles.load()
        if compose_letter(job, profile, packet.extraction) != packet.letter:
            raise InvalidLetter(
                [
                    (
                        "letter",
                        "the stored letter no longer matches the CV and posting; "
                        "prepare the review again",
                    )
                ]
            )
        # The score and the suggestions depend on more than the letter does.
        changed = packet.changed_inputs(job, profile)
        if changed:
            raise ReviewOutdated(changed)
        return self._approve.execute(application_id, idempotency_key)
