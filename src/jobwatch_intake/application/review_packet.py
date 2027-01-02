"""Layer: application.
Role: Snapshot shown on the review screen. It never submits an application.
Depends on: domain.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime

from jobwatch_intake.domain import fingerprint
from jobwatch_intake.domain.application import APPLICATION_ID_PATTERN
from jobwatch_intake.domain.cv_advice import CvSuggestion
from jobwatch_intake.domain.fit import FitAssessment
from jobwatch_intake.domain.job_posting import JOB_ID_PATTERN, JobPosting
from jobwatch_intake.domain.letter import CoverLetter
from jobwatch_intake.domain.profile import Profile
from jobwatch_intake.domain.scoring import Extraction
from jobwatch_intake.domain.summary import JobSummary


LETTER_LIMITATION = (
    "Code assembles the stored draft from fixed sentences, the posting title and company, and whole "
    "CV sections copied word for word. In API mode Claude may write the paragraphs instead; the "
    "Letter part says which version you see, and the check on it is on words, not meaning. Both "
    "trust the CV and the profile skill list: neither checks that a CV line is current or relevant, "
    "and a skill is matched by name only. Read every line."
)

INTENDED_ACTION = (
    "Prepare a draft cover letter and a fit score for a person to review. "
    "This system does not send the letter and does not open any employer or job-board page. "
    "The person applies outside this system, then may mark the application as submitted."
)


class UnreadableReview(Exception):
    """A stored review packet is damaged or was written in an older format."""

    def __init__(self, application_id: str):
        self.application_id = application_id
        super().__init__(
            f"review {application_id} was written by an older version or is damaged and cannot be "
            "shown; prepare the review again"
        )


class InvalidReviewPacket(Exception):
    """The review packet is missing required review material."""

    def __init__(self, errors: list[tuple[str, str]]):
        self.errors = errors
        super().__init__("; ".join(f"{field}: {message}" for field, message in errors))


@dataclass(frozen=True)
class ReviewPacket:
    application_id: str
    job_id: str
    summary: JobSummary | None
    extraction: Extraction
    fit: FitAssessment
    letter: CoverLetter
    cv_suggestions: tuple[CvSuggestion, ...]
    draft_id: str
    prepared_at: datetime
    # Fingerprints of the posting and the profile this review was made from.
    job_fingerprint: str
    profile_fingerprint: str
    shown_at: datetime | None = None
    disregarded_at: datetime | None = None
    # Why a side step produced nothing. The screen shows it, so a gap is never silent.
    summary_error: str = ""
    suggestions_error: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "cv_suggestions", tuple(self.cv_suggestions))
        errors: list[tuple[str, str]] = []
        if not isinstance(self.application_id, str) or APPLICATION_ID_PATTERN.fullmatch(
            self.application_id
        ) is None:
            errors.append(("application_id", "application_id must match ^app-[0-9a-f]{12}$"))
        if not isinstance(self.job_id, str) or JOB_ID_PATTERN.fullmatch(self.job_id) is None:
            errors.append(("job_id", "job_id must match ^job-[0-9a-f]{12}$"))
        if not isinstance(self.draft_id, str) or self.draft_id.strip() == "":
            errors.append(("draft_id", "draft_id must not be empty"))
        if not isinstance(self.prepared_at, datetime):
            errors.append(("prepared_at", "prepared_at must be a datetime"))
        for name in ("job_fingerprint", "profile_fingerprint"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value:
                errors.append((name, f"{name} must not be empty"))
        if self.summary is None and not self.summary_error:
            errors.append(("summary", "a missing summary must say why"))
        if self.suggestions_error and self.cv_suggestions:
            errors.append(("cv_suggestions", "a failed step has no suggestions"))
        if errors:
            raise InvalidReviewPacket(errors)

    @property
    def shown(self) -> bool:
        return self.shown_at is not None

    def changed_inputs(self, job: JobPosting, profile: Profile) -> tuple[str, ...]:
        """What is no longer what this review was made from, in words a person can read."""
        changed: list[str] = []
        if fingerprint.of_job(job) != self.job_fingerprint:
            changed.append("the posting")
        if fingerprint.of_profile(profile) != self.profile_fingerprint:
            changed.append("your CV or profile")
        return tuple(changed)

    def mark_shown(self, when: datetime) -> ReviewPacket:
        if self.shown_at is not None:
            return self
        return replace(self, shown_at=when)

    def mark_disregarded(self, when: datetime) -> ReviewPacket:
        return replace(self, disregarded_at=when)
