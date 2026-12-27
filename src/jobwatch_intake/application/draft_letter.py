"""Layer: application.
Role: Draft a cover letter through the letter port and refuse a draft that fails the claim checker.
Depends on: domain and the ports.
"""

from __future__ import annotations

from dataclasses import dataclass

from jobwatch_intake.application.check_claims import letter_is_approvable
from jobwatch_intake.application.ports import ClaimChecker, LetterDrafter
from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.letter import CoverLetter, InvalidLetter
from jobwatch_intake.domain.profile import Profile


@dataclass(frozen=True)
class DraftLetterResult:
    letter: CoverLetter
    approvable: bool


class DraftLetter:
    def __init__(self, drafter: LetterDrafter, checker: ClaimChecker):
        self._drafter = drafter
        self._checker = checker

    def execute(self, job: JobPosting, profile: Profile | None) -> DraftLetterResult:
        if profile is None:
            raise InvalidLetter([("profile", "a letter is not created without a CV")])
        letter = self._drafter.draft(job, profile)
        try:
            self._checker.check(letter, profile, job)  # type: ignore[misc]
        except TypeError:
            self._checker.check(letter, profile)
        return DraftLetterResult(
            letter=letter,
            approvable=letter_is_approvable(letter, profile, job),
        )
