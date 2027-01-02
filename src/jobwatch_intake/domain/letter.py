"""Layer: domain.
Role: Assemble a cover letter from fixed sentences, the posting title and company, and whole CV sections.
Depends on: the standard library, domain.job_posting, domain.profile, and domain.scoring.

No language model writes any part of the letter, so there is no claim to check afterwards.
The same posting, profile, and requirements always give the same letter.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from jobwatch_intake.domain.job_posting import JOB_ID_PATTERN, JobPosting
from jobwatch_intake.domain.profile import SECTION_ID_PATTERN, CvSection, Profile, SectionKind
from jobwatch_intake.domain.scoring import Extraction

GREETING = "Dear hiring team,"
INTRO = "I am writing to apply for the {title} position at {company}."
SKILLS_LINE = "Relevant skills from my CV: {skills}."
SECTIONS_HEADING = "From my CV:"
SECTION_BULLET = "- "
CLOSING = "Thank you."

# Used when no section mentions a skill the posting asks for.
BACKGROUND_KINDS = (SectionKind.summary, SectionKind.experience, SectionKind.project)


class InvalidLetter(Exception):
    """The letter breaks a business rule. errors is a list of (field, reason)."""

    def __init__(self, errors: list[tuple[str, str]]):
        self.errors = errors
        super().__init__("; ".join(f"{field}: {message}" for field, message in errors))


@dataclass(frozen=True)
class CoverLetter:
    """A letter and the ids of the CV sections copied into it, in letter order."""

    job_id: str
    body: str
    section_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        body = self.body.replace("\r\n", "\n").strip() if isinstance(self.body, str) else self.body
        section_ids = tuple(self.section_ids)
        object.__setattr__(self, "body", body)
        object.__setattr__(self, "section_ids", section_ids)
        errors: list[tuple[str, str]] = []
        if not isinstance(self.job_id, str) or JOB_ID_PATTERN.fullmatch(self.job_id) is None:
            errors.append(("job_id", "job_id must match ^job-[0-9a-f]{12}$"))
        if not isinstance(body, str) or body == "":
            errors.append(("body", "letter body must not be empty"))
        if not section_ids:
            errors.append(("section_ids", "a letter must copy at least one CV section"))
        for index, section_id in enumerate(section_ids):
            if not isinstance(section_id, str) or SECTION_ID_PATTERN.fullmatch(section_id) is None:
                errors.append((f"section_ids[{index}]", "section id must match ^cv-[a-z0-9-]{2,40}$"))
        if errors:
            raise InvalidLetter(errors)


def wanted_skills(extraction: Extraction) -> tuple[str, ...]:
    """Skills the posting names: required first, then preferred, each once, lowercase."""
    named = (*extraction.skills_required, *extraction.skills_preferred)
    return tuple(dict.fromkeys(skill.strip().lower() for skill in named if skill.strip()))


def find_skill(skill: str, text: str) -> str | None:
    """The skill as it is written in text, matched as a whole word, or None.

    "java" does not match "JavaScript" and "c" does not match "C++" or "C#".
    Different spellings ("Postgres", "PostgreSQL") are different skills.
    """
    words = skill.split()
    if not words:
        return None
    pattern = r"(?<!\w)" + r"\s+".join(map(re.escape, words)) + r"(?!\w|\+\+|#)"
    match = re.search(pattern, text, re.IGNORECASE)
    return None if match is None else match.group(0)


def skills_in(section: CvSection, skills: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(skill for skill in skills if find_skill(skill, section.text) is not None)


def declared_wanted_skills(profile: Profile, extraction: Extraction) -> tuple[str, ...]:
    """Skills the posting names that the person also listed on the profile.

    A skill that only appears in CV prose does not count: "I have not used X" mentions X too.
    """
    declared = set(profile.skills)
    return tuple(skill for skill in wanted_skills(extraction) if skill in declared)


def skills_as_written(profile: Profile, skills: tuple[str, ...]) -> tuple[str, ...]:
    """The wording of each skill in the first CV section that mentions it."""
    found: list[str] = []
    for skill in skills:
        for section in profile.sections:
            written = find_skill(skill, section.text)
            if written is not None:
                found.append(" ".join(written.split()))
                break
    return tuple(found)


def select_sections(profile: Profile, skills: tuple[str, ...]) -> tuple[CvSection, ...]:
    """Sections that mention a wanted skill, most skills first, then summary and experience.

    Never empty: a profile with neither kind and no match gives all of its sections.
    """
    matching = sorted(
        (section for section in profile.sections if skills_in(section, skills)),
        key=lambda section: -len(skills_in(section, skills)),
    )
    background = [
        section
        for section in profile.sections
        if section.kind in BACKGROUND_KINDS and not skills_in(section, skills)
    ]
    return tuple(matching + background) or profile.sections


def _one_line(value: str) -> str:
    # A posting title with line breaks must not add lines to the letter.
    return " ".join(value.split())


def compose_letter(job: JobPosting, profile: Profile, extraction: Extraction) -> CoverLetter:
    skills = declared_wanted_skills(profile, extraction)
    sections = select_sections(profile, skills)
    lines = [
        GREETING,
        "",
        INTRO.format(title=_one_line(job.title), company=_one_line(job.company)),
        "",
    ]
    written = skills_as_written(profile, skills)
    if written:
        lines += [SKILLS_LINE.format(skills=", ".join(written)), ""]
    lines.append(SECTIONS_HEADING)
    lines += [SECTION_BULLET + section.text for section in sections]
    lines += ["", CLOSING]
    return CoverLetter(
        job_id=job.id,
        body="\n".join(lines),
        section_ids=tuple(section.id for section in sections),
    )
