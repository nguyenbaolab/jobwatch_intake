"""Layer: application.
Role: List CV suggestions for one posting. The stored CV is not changed.
Depends on: domain.
"""

from __future__ import annotations

from jobwatch_intake.domain.cv_advice import CvSuggestion, suggest_cv_changes
from jobwatch_intake.domain.letter import InvalidLetter
from jobwatch_intake.domain.profile import Profile
from jobwatch_intake.domain.scoring import Extraction


class SuggestCv:
    def execute(self, profile: Profile | None, extraction: Extraction) -> tuple[CvSuggestion, ...]:
        """May be empty: then the CV already covers what the posting names."""
        if profile is None:
            raise InvalidLetter([("profile", "CV suggestions are not created without a CV")])
        return suggest_cv_changes(profile, extraction)
