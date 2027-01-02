"""Layer: application.
Role: The person pastes the description of a summary posting, which makes it a full posting.
Depends on: the standard library, domain, and application.
"""

from __future__ import annotations

from dataclasses import replace

from jobwatch_intake.application.ports import JobRepository
from jobwatch_intake.application.tracker import JobNotFound
from jobwatch_intake.domain.job_posting import (
    JOB_ID_PATTERN,
    MIN_TEXT_CHARS,
    InvalidJobPosting,
    JobPosting,
    Language,
)
from jobwatch_intake.domain.language_guess import guess_language

MAX_DESCRIPTION_CHARS = 20_000


class CompleteJob:
    def __init__(self, jobs: JobRepository):
        self._jobs = jobs

    def execute(self, job_id: str, description: str, language: str = "") -> JobPosting:
        """Keep the id, add the description, and clear summary_only.

        language is "fi", "en", "sv", or "vi"; empty means guess it from the description.
        Raise JobNotFound or InvalidJobPosting.
        """
        job = self._jobs.get(job_id) if JOB_ID_PATTERN.fullmatch(job_id) else None
        if job is None:
            raise JobNotFound(f"job {job_id} does not exist")
        if not job.summary_only:
            raise InvalidJobPosting([("job", "this posting already has its description")])
        description = description.replace("\r\n", "\n").strip()
        if not MIN_TEXT_CHARS <= len(description) <= MAX_DESCRIPTION_CHARS:
            raise InvalidJobPosting(
                [
                    (
                        "description",
                        f"paste {MIN_TEXT_CHARS} to {MAX_DESCRIPTION_CHARS} characters",
                    )
                ]
            )
        if language:
            if language not in ("fi", "en", "sv", "vi"):
                raise InvalidJobPosting([("language", "language must be fi, en, sv, or vi")])
            chosen = Language(language)
        else:
            chosen = guess_language(description) or job.language
            if chosen is Language.unknown:
                raise InvalidJobPosting([("language", "say which language: fi, en, sv, or vi")])
        full = replace(
            job,
            text=f"{job.text}\n\n{description}",
            language=chosen,
            summary_only=False,
        )
        self._jobs.save(full)
        return full
