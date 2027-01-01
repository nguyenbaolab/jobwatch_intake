"""Layer: domain.
Role: Decide which model size reads a posting.
Depends on: domain.job_posting.
"""

from __future__ import annotations

from jobwatch_intake.domain.job_posting import JobPosting, Language

SMALL = "small"
LARGE = "large"
# A first guess, not tuned on measurements.
SMALL_EXTRACT_MAX_CHARS = 2500


def summary_tier(job: JobPosting) -> str:
    """A summary is advice a person reads next to the posting, so the small model writes it."""
    return SMALL


def extraction_tier(job: JobPosting) -> str:
    """The requirements drive the score. Only a short English posting goes to the small model."""
    if job.language == Language.en and len(job.text) <= SMALL_EXTRACT_MAX_CHARS:
        return SMALL
    return LARGE
