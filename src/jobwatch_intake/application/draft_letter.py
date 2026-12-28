"""Layer: application.
Role: Assemble the cover letter for one posting from the CV. No language model is involved.
Depends on: domain.
"""

from __future__ import annotations

from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.letter import CoverLetter, InvalidLetter, compose_letter
from jobwatch_intake.domain.profile import Profile
from jobwatch_intake.domain.scoring import Extraction


class DraftLetter:
    def execute(
        self, job: JobPosting, profile: Profile | None, extraction: Extraction
    ) -> CoverLetter:
        if profile is None:
            raise InvalidLetter([("profile", "a letter is not created without a CV")])
        return compose_letter(job, profile, extraction)
