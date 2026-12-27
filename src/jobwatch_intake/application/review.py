"""Layer: application.
Role: Load a review packet, record that a person opened it, and submit only after that view.
Depends on: domain and the ports.
"""

from __future__ import annotations

from dataclasses import dataclass

from jobwatch_intake.application.audit import AuditLog
from jobwatch_intake.application.check_claims import StrictClaimChecker
from jobwatch_intake.application.ports import (
    ApplicationRepository,
    ClaimChecker,
    Clock,
    IdempotencyStore,
    JobRepository,
    ProfileRepository,
    ReviewRepository,
)
from jobwatch_intake.application.review_packet import (
    CLAIM_CHECK_LIMITATION,
    INTENDED_ACTION,
    ReviewPacket,
)
from jobwatch_intake.application.tracker import (
    ApplicationNotFound,
    ApproveSubmit,
    TrackerResult,
)
from jobwatch_intake.domain.application import Application, ApplicationStatus
from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.letter import InvalidLetter
from jobwatch_intake.domain.profile import Profile


class ReviewNotFound(Exception):
    """No review packet exists for this application."""


class ReviewNotShown(Exception):
    """The submit button cannot run before the review screen was shown for this application."""


class ReviewRefused(Exception):
    """The review action is not allowed in the current application state."""


@dataclass(frozen=True)
class ReviewView:
    packet: ReviewPacket
    job: JobPosting
    profile: Profile
    application: Application
    intended_action: str = INTENDED_ACTION
    limitation: str = CLAIM_CHECK_LIMITATION

    @property
    def can_submit(self) -> bool:
        return (
            self.packet.shown
            and self.application.status.value == "draft"
            and self.packet.disregarded_at is None
        )


class LoadReview:
    def __init__(
        self,
        reviews: ReviewRepository,
        jobs: JobRepository,
        profiles: ProfileRepository,
        applications: ApplicationRepository,
    ):
        self._reviews = reviews
        self._jobs = jobs
        self._profiles = profiles
        self._applications = applications

    def execute(self, application_id: str) -> ReviewView:
        packet = self._reviews.get(application_id)
        if packet is None:
            raise ReviewNotFound(f"review {application_id} does not exist")
        job = self._jobs.get(packet.job_id)
        application = self._applications.get(application_id)
        if job is None or application is None:
            raise ReviewNotFound(f"review {application_id} is missing its job or application")
        return ReviewView(
            packet=packet,
            job=job,
            profile=self._profiles.load(),
            application=application,
        )

    def list_all(self) -> tuple[ReviewView, ...]:
        views: list[ReviewView] = []
        for packet in self._reviews.list_all():
            views.append(self.execute(packet.application_id))
        return tuple(views)


class MarkReviewShown:
    def __init__(self, reviews: ReviewRepository, clock: Clock):
        self._reviews = reviews
        self._clock = clock

    def execute(self, application_id: str) -> ReviewPacket:
        packet = self._reviews.get(application_id)
        if packet is None:
            raise ReviewNotFound(f"review {application_id} does not exist")
        updated = packet.mark_shown(self._clock.now())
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
        jobs: JobRepository | None = None,
        profiles: ProfileRepository | None = None,
        checker: ClaimChecker | None = None,
        audit: AuditLog | None = None,
    ):
        self._reviews = reviews
        self._applications = applications
        self._jobs = jobs
        self._profiles = profiles
        self._checker = checker or StrictClaimChecker()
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
        if self._jobs is not None and self._profiles is not None:
            job = self._jobs.get(packet.job_id)
            if job is None:
                raise ReviewNotFound(f"review {application_id} is missing its job")
            profile = self._profiles.load()
            self._checker.check(packet.letter, profile, job)
        return self._approve.execute(application_id, idempotency_key)
