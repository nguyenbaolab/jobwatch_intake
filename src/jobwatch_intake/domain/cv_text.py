"""Layer: domain.
Role: Read the plain text of a CV into a Profile. Only what the text states is used.
Depends on: the standard library and domain.

The layout it understands: the name on the first line, "Location:" and "Years of experience:"
lines, and the headings Summary, Skills, Languages, Experience, and Education, each on its own
line. Anything it cannot find is reported, not guessed.
"""

from __future__ import annotations

import re
import unicodedata

from jobwatch_intake.domain.gold_label import Level
from jobwatch_intake.domain.profile import (
    CvSection,
    InvalidProfile,
    Profile,
    SectionKind,
    SpokenLanguage,
)

_HEADINGS: dict[str, SectionKind | None] = {
    "summary": SectionKind.summary,
    "profile": SectionKind.summary,
    "skills": SectionKind.skill,
    "technical skills": SectionKind.skill,
    "languages": SectionKind.language,
    "experience": SectionKind.experience,
    "work experience": SectionKind.experience,
    "projects": SectionKind.project,
    "education": SectionKind.education,
    # Known headings that end the section before them and are not copied into a letter.
    "certificates": None,
    "interests": None,
    "references": None,
    "contact": None,
}
_LOCATION = re.compile(r"^location\s*:\s*(.+)$", re.IGNORECASE)
_YEARS = re.compile(r"^years of experience\s*:\s*(\d{1,2})\s*$", re.IGNORECASE)
_BULLET = re.compile(r"^\s*[-*•·‣▪]\s*")
_LANGUAGE = re.compile(
    r"^([^\W\d_][^\W\d_ ]+)\s*(?:[-–:(]\s*|\s)(basic|good|fluent|native)\)?\.?$", re.IGNORECASE
)
_NUMBERED = (SectionKind.experience, SectionKind.project, SectionKind.education)


def _slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")[:40].strip("-")


def _heading(line: str) -> str | None:
    key = line.strip().rstrip(":").strip().lower()
    return key if key in _HEADINGS else None


def _blocks(lines: list[str]) -> list[str]:
    """Runs of lines separated by blank lines, each still a verbatim part of the text."""
    blocks: list[list[str]] = [[]]
    for line in lines:
        if line.strip():
            blocks[-1].append(line)
        elif blocks[-1]:
            blocks.append([])
    return ["\n".join(block).strip() for block in blocks if block]


def _items(body: str) -> list[str]:
    found: list[str] = []
    for line in body.split("\n"):
        line = _BULLET.sub("", line)
        # "Programming: Python, SQL" lists skills after a label.
        line = line.split(":", 1)[1] if re.match(r"^[^,;:]{2,30}:\s*\S", line) else line
        found.extend(part.strip().rstrip(".") for part in re.split(r"[,;|]|\s+and\s+", line))
    return [item for item in found if item]


def _languages(body: str, errors: list[tuple[str, str]]) -> list[SpokenLanguage]:
    found: list[SpokenLanguage] = []
    for line in body.split("\n"):
        for part in re.split(r"[,;|]", _BULLET.sub("", line)):
            part = part.strip()
            if not part:
                continue
            match = _LANGUAGE.match(part)
            if match is None:
                errors.append(
                    ("languages", f"'{part[:40]}' needs a level: basic, good, fluent, or native")
                )
                continue
            found.append(SpokenLanguage(match[1].lower(), Level(match[2].lower())))
    return found


def parse_cv(text: str) -> Profile:
    """Raise InvalidProfile with every field that is missing or breaks a rule."""
    text = "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").split("\n")).strip()
    lines = text.split("\n")
    errors: list[tuple[str, str]] = []

    name = lines[0].strip() if lines and _heading(lines[0]) is None else ""
    if not name:
        errors.append(("display_name", "the first line must be your name"))
    location = years = None
    parts: list[tuple[str, SectionKind, list[str]]] = []
    current: list[str] | None = None
    for line in lines[1:]:
        key = _heading(line)
        if key is not None:
            kind = _HEADINGS[key]
            current = None if kind is None else []
            if kind is not None:
                parts.append((line.strip().rstrip(":").strip(), kind, current))
        elif match := _LOCATION.match(line.strip()):
            location = location or match[1].strip()
        elif match := _YEARS.match(line.strip()):
            years = int(match[1]) if years is None else years
        elif current is not None:
            current.append(line)
    if location is None:
        errors.append(("location", "add a line 'Location: <city>'"))
    if years is None:
        errors.append(("years_experience", "add a line 'Years of experience: <number>'"))

    sections: list[CvSection] = []
    skills: list[str] = []
    languages: list[SpokenLanguage] = []
    counts: dict[SectionKind, int] = {}
    for heading, kind, body_lines in parts:
        blocks = _blocks(body_lines)
        if kind is SectionKind.skill:
            skills.extend(item.lower() for block in blocks for item in _items(block))
        if kind is SectionKind.language:
            languages.extend(item for block in blocks for item in _languages(block, errors))
        for block in blocks:
            counts[kind] = counts.get(kind, 0) + 1
            number = counts[kind]
            suffix = f"-{number}" if kind in _NUMBERED or number > 1 else ""
            first = _BULLET.sub("", block.split("\n")[0]).strip()
            title = first[:80] if kind in _NUMBERED else heading
            sections.append(CvSection(f"cv-{kind.value}{suffix}", kind, title, block))
    if not skills:
        errors.append(("skills", "add a 'Skills' heading with at least one skill under it"))
    if errors:
        raise InvalidProfile(errors)
    return Profile(
        id=f"profile-{_slug(name) or 'local'}",
        display_name=name,
        skills=tuple(dict.fromkeys(skills)),
        languages=tuple(languages),
        years_experience=years,
        location=location,
        sections=tuple(sections),
        cv_text=text,
    )
