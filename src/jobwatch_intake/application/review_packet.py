"""Layer: application.
Role: Snapshot shown on the review screen. It never submits an application.
Depends on: domain.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime

from jobwatch_intake.application.suggest_cv import CvEdit
from jobwatch_intake.domain.application import APPLICATION_ID_PATTERN
from jobwatch_intake.domain.fit import FitAssessment
from jobwatch_intake.domain.job_posting import JOB_ID_PATTERN
from jobwatch_intake.domain.letter import CoverLetter
from jobwatch_intake.domain.scoring import Extraction
from jobwatch_intake.domain.summary import JobSummary


CLAIM_CHECK_LIMITATION = (
    "Claim checking is lexical. It compares content words with the cited CV section, "
    "rejects unchecked characters, and rejects a dropped nearby negation. "
    "A false recombination of words that all appear in the same CV section can still pass. "
    "The reviewer must read each claim against the CV."
)

INTENDED_ACTION = (
    "Prepare a draft cover letter and a fit score for a person to review. "
    "This system does not send the letter and does not open any employer or job-board page. "
    "The person applies outside this system, then may mark the application as submitted."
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
    summary: JobSummary
    extraction: Extraction
    fit: FitAssessment
    letter: CoverLetter
    cv_edits: tuple[CvEdit, ...]
    draft_id: str
    prepared_at: datetime
    shown_at: datetime | None = None
    disregarded_at: datetime | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "cv_edits", tuple(self.cv_edits))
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
        if errors:
            raise InvalidReviewPacket(errors)

    @property
    def shown(self) -> bool:
        return self.shown_at is not None

    def mark_shown(self, when: datetime) -> ReviewPacket:
        if self.shown_at is not None:
            return self
        return replace(self, shown_at=when)

    def mark_disregarded(self, when: datetime) -> ReviewPacket:
        return replace(self, disregarded_at=when)
