"""Layer: domain.
Role: Suggest how the person could change their CV for one posting, using fixed sentences only.
Depends on: the standard library, domain.letter, domain.profile, and domain.scoring.

Code writes every sentence. A skill name in quotation marks is the extractor's reading of the posting,
not a sentence of this module; the extractor keeps it to a short name. No CV text is written and the
stored CV is not changed.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from jobwatch_intake.domain.letter import (
    InvalidLetter,
    declared_wanted_skills,
    skills_in,
    wanted_skills,
)
from jobwatch_intake.domain.profile import SECTION_ID_PATTERN, Profile, SectionKind
from jobwatch_intake.domain.scoring import Extraction

MOVE_UP = 'Move the section "{title}" higher in your CV: it mentions {skills}, which the posting names.'
ADD_EXAMPLE = (
    'The posting {asks} "{skill}" and your profile lists it, but no experience section in your CV '
    "mentions it. If you have really used it, add an example."
)
MISSING_SKILL = (
    'The posting {asks} "{skill}", and your profile skills do not list it. '
    "Add it to your CV only if it is true."
)


class SuggestionKind(str, Enum):
    move_up = "move_up"
    add_example = "add_example"
    missing_skill = "missing_skill"


@dataclass(frozen=True)
class CvSuggestion:
    """One piece of advice. move_up names a section; the other kinds name a skill."""

    kind: SuggestionKind
    advice: str
    section_id: str | None = None
    skill: str | None = None

    def __post_init__(self) -> None:
        errors: list[tuple[str, str]] = []
        if not isinstance(self.kind, SuggestionKind):
            errors.append(("kind", "kind must be move_up, add_example, or missing_skill"))
        if not isinstance(self.advice, str) or not self.advice.strip():
            errors.append(("advice", "advice must not be empty"))
        if self.kind == SuggestionKind.move_up:
            if not isinstance(self.section_id, str) or SECTION_ID_PATTERN.fullmatch(self.section_id) is None:
                errors.append(("section_id", "section_id must match ^cv-[a-z0-9-]{2,40}$"))
        elif not isinstance(self.skill, str) or not self.skill.strip():
            errors.append(("skill", "skill must not be empty"))
        if errors:
            raise InvalidLetter(errors)


def _move_up(profile: Profile, skills: tuple[str, ...]) -> list[CvSuggestion]:
    """A section that mentions a wanted skill but sits below one that mentions none.

    The summary is left out on both sides: it normally stays at the top.
    """
    found: list[CvSuggestion] = []
    unrelated_above = False
    for section in profile.sections:
        if section.kind == SectionKind.summary:
            continue
        mentioned = skills_in(section, skills)
        if not mentioned:
            unrelated_above = True
        elif unrelated_above:
            found.append(
                CvSuggestion(
                    kind=SuggestionKind.move_up,
                    advice=MOVE_UP.format(
                        title=section.title, skills=", ".join(f'"{skill}"' for skill in mentioned)
                    ),
                    section_id=section.id,
                )
            )
    return found


def suggest_cv_changes(profile: Profile, extraction: Extraction) -> tuple[CvSuggestion, ...]:
    """Move a relevant section up, add a real example, or note a skill the CV does not list."""
    declared = declared_wanted_skills(profile, extraction)
    required = {skill.strip().lower() for skill in extraction.skills_required}
    experience = [section for section in profile.sections if section.kind == SectionKind.experience]
    suggestions = _move_up(profile, declared)
    missing: list[CvSuggestion] = []
    for skill in wanted_skills(extraction):
        asks = "asks for" if skill in required else "prefers"
        if skill not in declared:
            missing.append(
                CvSuggestion(
                    kind=SuggestionKind.missing_skill,
                    advice=MISSING_SKILL.format(asks=asks, skill=skill),
                    skill=skill,
                )
            )
        elif not any(skills_in(section, (skill,)) for section in experience):
            suggestions.append(
                CvSuggestion(
                    kind=SuggestionKind.add_example,
                    advice=ADD_EXAMPLE.format(asks=asks, skill=skill),
                    skill=skill,
                )
            )
    return tuple(suggestions + missing)
