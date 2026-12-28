"""Layer: domain.
Role: Fingerprint what a review was made from, so a later change to it can be seen.
Depends on: the standard library, domain.job_posting, and domain.profile.
"""

from __future__ import annotations

import hashlib
import json

from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.profile import Profile


def _digest(data: object) -> str:
    # ensure_ascii keeps any string encodable.
    text = json.dumps(data, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def of_job(job: JobPosting) -> str:
    """Everything in a posting that a person reads or that is scored.

    captured_at is left out: saving the same posting again changes only that.
    """
    return _digest(
        [
            job.title,
            job.company,
            job.location,
            job.url,
            job.language.value,
            None if job.deadline is None else job.deadline.isoformat(),
            None if job.published_at is None else job.published_at.isoformat(),
            job.text,
        ]
    )


def of_profile(profile: Profile) -> str:
    """Everything in a profile that the score, the letter, or the suggestions can use."""
    return _digest(
        [
            list(profile.skills),
            [[item.name, item.level.value] for item in profile.languages],
            profile.years_experience,
            profile.location,
            [[item.id, item.kind.value, item.title, item.text] for item in profile.sections],
            profile.cv_text,
        ]
    )
