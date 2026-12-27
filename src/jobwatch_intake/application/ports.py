"""Layer: application.
Role: Ports the use cases use to reach the outside world.
Depends on: the standard library and domain.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, Sequence

from jobwatch_intake.application.llm import LlmClient, LlmCompletion, LlmMessage
from jobwatch_intake.application.review_packet import ReviewPacket
from jobwatch_intake.domain.application import Application
from jobwatch_intake.domain.fit import FitAssessment
from jobwatch_intake.domain.gold_label import GoldLabel
from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.letter import CoverLetter, CvSuggestion
from jobwatch_intake.domain.profile import Profile
from jobwatch_intake.domain.scoring import Extraction
from jobwatch_intake.domain.summary import JobSummary

# Re-export so later tasks can import LLM types from the ports module.
__all__ = [
    "ApplicationRepository",
    "ClaimChecker",
    "Clock",
    "CvAdvisor",
    "DraftRepository",
    "FitAssessor",
    "IdempotencyRecord",
    "IdempotencyStore",
    "JobExtractor",
    "JobRepository",
    "JobSummarizer",
    "LetterDraft",
    "LetterDrafter",
    "LlmClient",
    "LlmCompletion",
    "LlmMessage",
    "PredictionSource",
    "ProfileRepository",
    "ReviewPacket",
    "ReviewRepository",
]


class JobRepository(Protocol):
    def exists(self, job_id: str) -> bool:
        """Whether this posting is already in the store."""

    def locate(self, job_id: str) -> str:
        """Path printed when the posting is saved or already present."""

    def save(self, job: JobPosting) -> str:
        """Write the posting and return the path that was written."""

    def get(self, job_id: str) -> JobPosting | None:
        """Return the saved posting, or None when it is missing."""


class Clock(Protocol):
    def now(self) -> datetime:
        """The current time. The system clock returns UTC, rounded to the second."""


class PredictionSource(Protocol):
    def predict(self, labels: Sequence[GoldLabel]) -> Sequence[Extraction]:
        """Extractions the source can produce. A missing job_id is a missing prediction."""


class ProfileRepository(Protocol):
    def load(self) -> Profile:
        """Return the signed-in user's profile. There is one local profile in v0.1."""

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
class IdempotencyRecord:
    key: str
    fingerprint: str
    result: dict[str, str]


class DraftRepository(Protocol):
    def get(self, draft_id: str) -> LetterDraft | None:
        """Return one draft, or None when it is missing."""

    def save(self, draft: LetterDraft) -> str:
        """Write the draft internally. This does not send the letter."""


class IdempotencyStore(Protocol):
    def get(self, key: str) -> IdempotencyRecord | None:
        """Return the first result stored for this key, or None."""

    def put(self, record: IdempotencyRecord) -> None:
        """Store the first result for this key."""


class JobExtractor(Protocol):
    def extract(self, job: JobPosting) -> Extraction:
        """Read one saved posting and return an Extraction. Task 188 implements this."""


class JobSummarizer(Protocol):
    def summarize(self, job: JobPosting) -> JobSummary:
        """Return a short summary of one saved posting. Task 188 implements this."""


class FitAssessor(Protocol):
    def assess(self, job: JobPosting, profile: Profile) -> FitAssessment:
        """Score fit and give reasons that quote the posting. Task 188 implements this."""


class LetterDrafter(Protocol):
    def draft(self, job: JobPosting, profile: Profile) -> CoverLetter:
        """Draft a letter whose claims point at CV sections. Task 189 implements this."""


class CvAdvisor(Protocol):
    def suggest(self, job: JobPosting, profile: Profile) -> Sequence[CvSuggestion]:
        """Suggest CV edits for one posting. Task 189 implements this."""


class ClaimChecker(Protocol):
    def check(
        self,
        letter: CoverLetter,
        profile: Profile,
        job: JobPosting | None = None,
    ) -> None:
        """Raise when a claim cannot be traced to the CV. job supplies allowed templates."""


class ReviewRepository(Protocol):
    def get(self, application_id: str) -> ReviewPacket | None:
        """Return the stored review packet, or None when it is missing."""

    def save(self, packet: ReviewPacket) -> str:
        """Write the review packet. This does not change application status."""

    def list_all(self) -> Sequence[ReviewPacket]:
        """Every stored review packet, for the review index."""
