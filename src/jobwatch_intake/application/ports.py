"""Layer: application.
Role: Ports the use cases use to reach the outside world.
Depends on: the standard library and domain.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, Sequence

from jobwatch_intake.application.review_packet import ReviewPacket
from jobwatch_intake.domain.application import Application
from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.letter import CoverLetter
from jobwatch_intake.domain.profile import Profile
from jobwatch_intake.domain.scoring import Extraction
from jobwatch_intake.domain.summary import JobSummary

# Re-export so later tasks can import LLM types from the ports module.
__all__ = [
    "ApplicationRepository",
    "Clock",
    "DraftRepository",
    "IdempotencyRecord",
    "IdempotencyStore",
    "JobExtractor",
    "JobRepository",
    "JobSummarizer",
    "LetterDraft",
    "PredictionFailure",
    "PredictionSource",
    "Predictions",
    "ProfileRepository",
    "ReviewPacket",
    "ReviewRepository",
    "TextDraft",
    "UnreadableApplication",
    "UnreadableDraft",
    "UnreadableIdempotencyRecords",
    "UnreadableJob",
    "UnreadableProfile",
]


class UnreadableJob(Exception):
    """A stored posting exists but cannot be read back."""


class UnreadableProfile(Exception):
    """The profile is missing or its file cannot be parsed. A broken rule raises InvalidProfile."""


class UnreadableApplication(Exception):
    """A stored application exists but cannot be read back."""


class UnreadableDraft(Exception):
    """A stored text draft exists but cannot be read back."""


class UnreadableIdempotencyRecords(Exception):
    """The stored idempotency keys cannot be read. Writing on would lose replay protection."""

    def __init__(self):
        super().__init__(
            "The file of repeated-request keys (idempotency.json) is damaged. Nothing was written. "
            "Move it aside to start an empty one."
        )


class JobRepository(Protocol):
    def exists(self, job_id: str) -> bool:
        """Whether this posting is already in the store."""

    def locate(self, job_id: str) -> str:
        """Path printed when the posting is saved or already present."""

    def save(self, job: JobPosting) -> str:
        """Write the posting and return the path that was written."""

    def get(self, job_id: str) -> JobPosting | None:
        """Return the saved posting, or None when it is missing. Raise UnreadableJob when damaged."""

    def list_all(self) -> Sequence[JobPosting]:
        """Every readable saved posting. A damaged one is left out and logged."""


class Clock(Protocol):
    def now(self) -> datetime:
        """The current time. The system clock returns UTC, rounded to the second."""


@dataclass(frozen=True)
class PredictionFailure:
    """A posting the source tried and could not produce a prediction for."""

    job_id: str
    reason: str


@dataclass(frozen=True)
class Predictions:
    items: tuple[Extraction, ...]
    failures: tuple[PredictionFailure, ...] = ()


class PredictionSource(Protocol):
    def predict(self, job_ids: Sequence[str]) -> Predictions:
        """Extractions the source can produce. A missing job_id is a missing prediction.

        The source gets job ids only, so it cannot see the labels it is scored against.
        """


class ProfileRepository(Protocol):
    def load(self) -> Profile:
        """Return the user's profile. There is one local profile in v0.1.

        Raise UnreadableProfile when there is none to read.
        """

    def save(self, profile: Profile) -> str:
        """Write the profile and return the path that was written."""


class ApplicationRepository(Protocol):
    def get(self, application_id: str) -> Application | None:
        """Return one application, or None when it is missing."""

    def get_by_job(self, job_id: str) -> Application | None:
        """Return the application for this posting, or None."""

    def save(self, application: Application) -> str:
        """Write the application and return the path that was written."""

    def list_all(self) -> Sequence[Application]:
        """Every stored application, for the later review screen."""


@dataclass(frozen=True)
class LetterDraft:
    """A stored letter draft. Saving a draft never sends it."""

    id: str
    job_id: str
    application_id: str
    letter: CoverLetter
    saved_at: datetime
    status: str = "draft"


@dataclass(frozen=True)
class TextDraft:
    """Free text a caller saved for one application. It is not checked against the CV.

    It is stored beside the letter that code assembles and never replaces it.
    """

    id: str
    job_id: str
    application_id: str
    text: str
    saved_at: datetime
    status: str = "draft"


@dataclass(frozen=True)
class IdempotencyRecord:
    key: str
    fingerprint: str
    result: dict[str, str]


class DraftRepository(Protocol):
    def get(self, draft_id: str) -> LetterDraft | None:
        """Return one draft, or None when it is missing."""

    def save(self, draft: LetterDraft) -> str:
        """Write the draft internally. This does not send the letter."""

    def get_text(self, draft_id: str) -> TextDraft | None:
        """Return one text draft, or None when it is missing. Raise UnreadableDraft when damaged."""

    def save_text(self, draft: TextDraft) -> str:
        """Write the text draft internally. This does not send it."""


class IdempotencyStore(Protocol):
    def get(self, key: str) -> IdempotencyRecord | None:
        """Return the first result stored for this key, or None."""

    def put(self, record: IdempotencyRecord) -> None:
        """Store the first result for this key."""


class JobExtractor(Protocol):
    def extract(self, job: JobPosting) -> Extraction:
        """Read one saved posting and return an Extraction. Raise LlmError when it cannot."""


class JobSummarizer(Protocol):
    def summarize(self, job: JobPosting) -> JobSummary:
        """Return a short summary of one saved posting. Raise LlmError when it cannot."""


class ReviewRepository(Protocol):
    def get(self, application_id: str) -> ReviewPacket | None:
        """Return the stored review packet, or None when it is missing."""

    def save(self, packet: ReviewPacket) -> str:
        """Write the review packet. This does not change application status."""

    def list_all(self) -> Sequence[ReviewPacket]:
        """Every readable review packet, for the review index."""

    def list_unreadable(self) -> Sequence[str]:
        """Application ids whose stored packet cannot be read. get raises UnreadableReview for them."""
