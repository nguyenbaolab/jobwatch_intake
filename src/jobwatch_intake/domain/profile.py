"""Layer: domain.
Role: A candidate profile and the CV sections a letter claim can point to.
Depends on: the standard library and domain.gold_label.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

from jobwatch_intake.domain.gold_label import Level

PROFILE_ID_PATTERN = re.compile(r"^profile-[a-z0-9-]{2,40}$")
SECTION_ID_PATTERN = re.compile(r"^cv-[a-z0-9-]{2,40}$")
MIN_CV_CHARS = 80
MAX_TITLE_CHARS = 200


class SectionKind(str, Enum):
    summary = "summary"
    skill = "skill"
    language = "language"
    experience = "experience"
    project = "project"
    education = "education"


class InvalidProfile(Exception):
    """The profile breaks a business rule. errors is a list of (field, reason)."""

    def __init__(self, errors: list[tuple[str, str]]):
        self.errors = errors
        super().__init__("; ".join(f"{field}: {message}" for field, message in errors))


def _as_stripped(value: object) -> object:
    return value.strip() if isinstance(value, str) else value


def _clean_skills(skills: tuple[str, ...], errors: list[tuple[str, str]]) -> tuple[str, ...]:
    cleaned = tuple(item.strip().lower() for item in skills)
    if any(not item for item in cleaned):
        errors.append(("skills", "skill is empty"))
    if len(set(cleaned)) != len(cleaned):
        errors.append(("skills", "skill is duplicated"))
    return cleaned


@dataclass(frozen=True)
class SpokenLanguage:
    name: str
    level: Level

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _as_stripped(self.name) if isinstance(self.name, str) else self.name)


@dataclass(frozen=True)
class CvSection:
    """One CV excerpt with a stable id. Letter claims point at this id."""

    id: str
    kind: SectionKind
    title: str
    text: str
    # True for a section the person added or rewrote: their own statement, not part of the CV.
    added_by_user: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "title", _as_stripped(self.title) if isinstance(self.title, str) else self.title)
        object.__setattr__(self, "text", self.text.replace("\r\n", "\n").strip() if isinstance(self.text, str) else self.text)


@dataclass(frozen=True)
class Profile:
    id: str
    display_name: str
    skills: tuple[str, ...]
    languages: tuple[SpokenLanguage, ...]
    years_experience: int
    location: str
    sections: tuple[CvSection, ...]
    cv_text: str

    def __post_init__(self) -> None:
        display_name = _as_stripped(self.display_name)
        location = _as_stripped(self.location)
        cv_text = self.cv_text.replace("\r\n", "\n").strip() if isinstance(self.cv_text, str) else self.cv_text
        skills = _clean_skills(tuple(self.skills), [])
        languages = tuple(self.languages)
        sections = tuple(self.sections)
        object.__setattr__(self, "display_name", display_name)
        object.__setattr__(self, "location", location)
        object.__setattr__(self, "cv_text", cv_text)
        object.__setattr__(self, "skills", skills)
        object.__setattr__(self, "languages", languages)
        object.__setattr__(self, "sections", sections)

        errors: list[tuple[str, str]] = []
        _clean_skills(skills, errors)
        if not isinstance(self.id, str) or PROFILE_ID_PATTERN.fullmatch(self.id) is None:
            errors.append(("id", "id must match ^profile-[a-z0-9-]{2,40}$"))
        if not isinstance(display_name, str) or len(display_name) < 2:
            errors.append(("display_name", "display_name must be at least 2 characters"))
        if not isinstance(location, str) or len(location) < 2:
            errors.append(("location", "location must be at least 2 characters"))
        years = self.years_experience
        if isinstance(years, bool) or not isinstance(years, int) or years < 0 or years > 30:
            errors.append(("years_experience", "years_experience must be from 0 to 30"))
        if not isinstance(cv_text, str) or len(cv_text) < MIN_CV_CHARS:
            errors.append(("cv_text", f"cv_text must be at least {MIN_CV_CHARS} characters"))
        if not languages:
            errors.append(("languages", "at least one language is required"))
        seen_languages: set[str] = set()
        for index, language in enumerate(languages):
            if not isinstance(language, SpokenLanguage):
                errors.append(("languages", "each language must be a SpokenLanguage"))
                continue
            if not isinstance(language.name, str) or len(language.name) < 2:
                errors.append((f"languages[{index}]", "language name must be at least 2 characters"))
            if not isinstance(language.level, Level) or language.level == Level.unspecified:
                errors.append((f"languages[{index}]", "language level must be basic, good, fluent, or native"))
            key = language.name.lower() if isinstance(language.name, str) else ""
            if key in seen_languages:
                errors.append(("languages", "language is duplicated"))
            seen_languages.add(key)
        if not sections:
            errors.append(("sections", "at least one CV section is required"))
        seen_ids: set[str] = set()
        for index, section in enumerate(sections):
            if not isinstance(section, CvSection):
                errors.append(("sections", "each section must be a CvSection"))
                continue
            if not isinstance(section.id, str) or SECTION_ID_PATTERN.fullmatch(section.id) is None:
                errors.append((f"sections[{index}].id", "section id must match ^cv-[a-z0-9-]{2,40}$"))
            if section.id in seen_ids:
                errors.append(("sections", "section id is duplicated"))
            seen_ids.add(section.id)
            if not isinstance(section.kind, SectionKind):
                errors.append((f"sections[{index}].kind", "kind must be summary, skill, language, experience, project, or education"))
            if not isinstance(section.title, str) or len(section.title) < 2:
                errors.append((f"sections[{index}].title", "title must be at least 2 characters"))
            elif len(section.title) > MAX_TITLE_CHARS:
                errors.append(
                    (f"sections[{index}].title", f"title must be at most {MAX_TITLE_CHARS} characters")
                )
            if not isinstance(section.text, str) or len(section.text) < 8:
                errors.append((f"sections[{index}].text", "section text must be at least 8 characters"))
            elif (
                not section.added_by_user
                and isinstance(cv_text, str)
                and section.text not in cv_text
            ):
                errors.append((f"sections[{index}].text", "section text must be a verbatim substring of cv_text"))
        if errors:
            raise InvalidProfile(errors)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Profile):
            return NotImplemented
        return self.id == other.id

    def __hash__(self) -> int:
        return hash(self.id)

    def section(self, section_id: str) -> CvSection:
        for item in self.sections:
            if item.id == section_id:
                return item
        raise InvalidProfile([("sections", f"section {section_id} does not exist")])

    def contains_quote(self, quote: str) -> bool:
        return isinstance(quote, str) and quote != "" and quote in self.cv_text
