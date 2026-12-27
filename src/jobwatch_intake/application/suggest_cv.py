"""Layer: application.
Role: Suggest CV edits with before and after text. The stored CV is not changed.
Depends on: the standard library, domain, and the ports.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, Sequence

from jobwatch_intake.application.check_claims import uncovered_content_words
from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.letter import CvSuggestion, InvalidLetter
from jobwatch_intake.domain.profile import InvalidProfile, Profile


@dataclass(frozen=True)
class CvEdit:
    section_id: str
    before: str
    after: str
    reason: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "before", self.before.strip() if isinstance(self.before, str) else self.before)
        object.__setattr__(self, "after", self.after.strip() if isinstance(self.after, str) else self.after)
        object.__setattr__(self, "reason", self.reason.strip() if isinstance(self.reason, str) else self.reason)
        errors: list[tuple[str, str]] = []
        if not isinstance(self.before, str) or self.before == "":
            errors.append(("before", "before text must not be empty"))
        if not isinstance(self.after, str) or self.after == "":
            errors.append(("after", "after text must not be empty"))
        if not isinstance(self.reason, str) or self.reason == "":
            errors.append(("reason", "reason must not be empty"))
        if errors:
            raise InvalidLetter(errors)

    @property
    def advice(self) -> str:
        return f"Before: {self.before}\nAfter: {self.after}\n{self.reason}"

    def as_suggestion(self) -> CvSuggestion:
        return CvSuggestion(section_id=self.section_id, advice=self.advice)


class CvEditSource(Protocol):
    def suggest_edits(self, job: JobPosting, profile: Profile) -> Sequence[CvEdit]:
        """Return before/after edits. Implementations must not write the CV."""


class SuggestCv:
    def __init__(self, advisor: CvEditSource):
        self._advisor = advisor

    def execute(self, job: JobPosting, profile: Profile | None) -> tuple[CvEdit, ...]:
        if profile is None:
            raise InvalidLetter([("profile", "CV suggestions are not created without a CV")])
        edits = tuple(self._advisor.suggest_edits(job, profile))
        errors: list[tuple[str, str]] = []
        if not edits:
            errors.append(("suggestions", "at least one CV suggestion is required"))
        for index, edit in enumerate(edits):
            try:
                section = profile.section(edit.section_id)
            except InvalidProfile:
                errors.append((f"suggestions[{index}].section_id", f"section {edit.section_id} does not exist"))
                continue
            if edit.before != section.text:
                errors.append(
                    (
                        f"suggestions[{index}].before",
                        "before text must match the current CV section",
                    )
                )
            missing = uncovered_content_words(edit.after, section.text)
            if missing:
                errors.append(
                    (
                        f"suggestions[{index}].after",
                        f"{', '.join(missing)} is not covered by the cited CV section",
                    )
                )
        if errors:
            raise InvalidLetter(errors)
        return edits
