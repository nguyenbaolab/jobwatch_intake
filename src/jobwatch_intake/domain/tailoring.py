"""Layer: domain.
Role: Build a tailored letter and CV advice from a plan a model made.
Depends on: the standard library, domain.job_posting, domain.letter, domain.letter_prose,
domain.profile, and domain.scoring.

A plan holds ids and skill names, and may hold letter paragraphs. Code looks every id up in the CV,
and a plan that points at anything else is refused as a whole. The paragraphs are used only when they
pass domain.letter_prose; otherwise the letter is the chosen CV lines, copied word for word. Either
way the CV is only cut between whole sentences or list items, and the person reads the result.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.letter import (
    CLOSING,
    GREETING,
    INTRO,
    SECTION_BULLET,
    SECTIONS_HEADING,
    SKILLS_LINE,
    CoverLetter,
    declared_wanted_skills,
    skills_as_written,
)
from jobwatch_intake.domain.letter_prose import Evidence, Sentence, check_prose, clean
from jobwatch_intake.domain.profile import CvSection, Profile
from jobwatch_intake.domain.scoring import Extraction

MAX_LETTER_UNITS = 12
MAX_LEAD_UNITS = 8

_BULLET = re.compile(r"^\s*(?:[-*•–]|\d{1,2}[.)])\s+")
# A sentence ends here only when the next one starts with a capital letter.
_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+(?=[A-ZÅÄÖ])")
_ABBREVIATION = re.compile(r"(?:\b(?:e\.g|i\.e|etc|vs|approx|incl|Dr|Mr|Ms|Mrs|St|No)|\b[A-Z])\.$")
# A sentence that starts like this leans on the one before it, so the two stay together.
_LEANS_BACK = re.compile(
    r"^(?:However|But|This|That|These|Those|It|They|Although|Though|Only|Not|None|Neither|Nor|Except)\b"
)


class InvalidPlan(Exception):
    """The plan names something that is not in the CV, or a skill it may not emphasize."""


@dataclass(frozen=True)
class CvUnit:
    """One sentence or list item of one CV section, in the CV's own words."""

    id: str
    section_id: str
    text: str


@dataclass(frozen=True)
class TailorPlan:
    """References (unit ids, section ids, skill names) and the paragraphs, if the model wrote any."""

    letter_units: tuple[str, ...]
    skills: tuple[str, ...]
    section_order: tuple[str, ...]
    lead_units: tuple[str, ...]
    paragraphs: tuple[tuple[Sentence, ...], ...] = ()


@dataclass(frozen=True)
class Tailored:
    letter: CoverLetter
    # Every section of the CV, the suggested order first. Nothing is dropped.
    section_order: tuple[str, ...]
    # Lines of the CV worth putting first for this posting.
    lead_units: tuple[CvUnit, ...]
    skills: tuple[str, ...]
    # True when the letter is the model's paragraphs, False when it is copied CV lines.
    written: bool = False
    # Why the paragraphs were not used.
    rejected: tuple[str, ...] = ()


def _blocks(text: str) -> list[str]:
    """Paragraphs and list items. Wrapped lines, and a list under a "...:" heading, stay whole."""
    blocks: list[list[str]] = []
    headed = False
    ended = True
    for line in text.split("\n"):
        if not line.strip():
            ended = not headed
            continue
        starts = ended or (not headed and (_BULLET.match(line) or blocks[-1][-1].rstrip()[-1] in ".!?"))
        if starts:
            blocks.append([])
            headed = False
        blocks[-1].append(line)
        headed = headed or line.rstrip().endswith(":")
        ended = False
    return ["\n".join(block) for block in blocks]


def _sentences(block: str) -> list[str]:
    if any(line.rstrip().endswith(":") for line in block.split("\n")):
        return [block]
    found: list[str] = []
    start = 0
    for match in _SENTENCE_BREAK.finditer(block):
        if _ABBREVIATION.search(block[: match.start()]) or _LEANS_BACK.match(block[match.end() :]):
            continue
        found.append(block[start : match.start()])
        start = match.end()
    found.append(block[start:])
    return found


def section_units(section: CvSection) -> tuple[CvUnit, ...]:
    texts = [
        " ".join(_BULLET.sub("", sentence).split())
        for block in _blocks(section.text)
        for sentence in _sentences(block)
    ]
    return tuple(
        CvUnit(f"{section.id}#{number}", section.id, text)
        for number, text in enumerate((text for text in texts if text), start=1)
    )


def cv_units(profile: Profile) -> tuple[CvUnit, ...]:
    return tuple(unit for section in profile.sections for unit in section_units(section))


def _known(ids: tuple[str, ...], allowed: dict[str, object], what: str) -> tuple[str, ...]:
    unknown = [item for item in ids if item not in allowed]
    if unknown:
        raise InvalidPlan(f"the plan names {len(unknown)} {what} that the CV does not have")
    return tuple(dict.fromkeys(ids))


def _one_line(value: str) -> str:
    return " ".join(value.split())


def build_tailored(
    job: JobPosting, profile: Profile, extraction: Extraction, plan: TailorPlan
) -> Tailored:
    """Raise InvalidPlan when the plan points outside the CV. Never repairs a plan."""
    units = {unit.id: unit for unit in cv_units(profile)}
    sections = {section.id: section for section in profile.sections}
    chosen = _known(plan.letter_units, units, "lines")
    if not chosen:
        raise InvalidPlan("the plan puts no line of the CV in the letter")
    lead = _known(plan.lead_units, units, "lines")
    order = _known(plan.section_order, sections, "sections")
    order += tuple(section_id for section_id in sections if section_id not in order)
    wanted = declared_wanted_skills(profile, extraction)
    skills = tuple(dict.fromkeys(skill.strip().lower() for skill in plan.skills))
    if any(skill not in wanted for skill in skills):
        raise InvalidPlan("the plan emphasizes a skill that is not both on the profile and in the posting")

    chosen_set = set(chosen[:MAX_LETTER_UNITS])
    used: list[str] = []
    body_lines: list[str] = []
    # Sections in the plan's order; inside a section, lines keep the order of the CV.
    for section_id in order:
        picked = [unit for unit in section_units(sections[section_id]) if unit.id in chosen_set]
        if picked:
            used.append(section_id)
            body_lines += [SECTION_BULLET + unit.text for unit in picked]

    lines = [
        GREETING,
        "",
        INTRO.format(title=_one_line(job.title), company=_one_line(job.company)),
        "",
    ]
    written = skills_as_written(profile, skills)
    if written:
        lines += [SKILLS_LINE.format(skills=", ".join(written)), ""]
    lines += [SECTIONS_HEADING, *body_lines, "", CLOSING]
    body = "\n".join(lines)
    extra = untraceable_lines(body, job, profile)
    if extra:
        raise InvalidPlan("the built letter holds a line the CV does not support")
    evidence = {
        unit.id: Evidence(unit.text, sections[unit.section_id].title) for unit in units.values()
    }
    rejected = check_prose(plan.paragraphs, evidence, profile)
    if not rejected:
        written_paragraphs = [
            " ".join(clean(sentence.text) for sentence in paragraph)
            for paragraph in plan.paragraphs
            if paragraph
        ]
        body = "\n\n".join(
            [
                GREETING,
                INTRO.format(title=_one_line(job.title), company=_one_line(job.company)),
                *written_paragraphs,
                CLOSING,
            ]
        )
        cited = {
            units[line].section_id
            for paragraph in plan.paragraphs
            for sentence in paragraph
            for line in sentence.lines
        }
        used = [section_id for section_id in order if section_id in cited]
    return Tailored(
        letter=CoverLetter(job_id=job.id, body=body, section_ids=tuple(used)),
        written=not rejected,
        rejected=rejected,
        section_order=order,
        lead_units=tuple(units[item] for item in lead[:MAX_LEAD_UNITS]),
        skills=skills,
    )


def untraceable_lines(body: str, job: JobPosting, profile: Profile) -> tuple[str, ...]:
    """Lines of a letter that are neither a fixed sentence nor words of the CV.

    An independent check of what code built. It also works on a letter a person has edited.
    """
    fixed = {
        "",
        GREETING,
        INTRO.format(title=_one_line(job.title), company=_one_line(job.company)),
        SECTIONS_HEADING,
        CLOSING,
    }
    copied = {SECTION_BULLET + unit.text for unit in cv_units(profile)}
    # The code-only letter copies whole sections, which may run over several lines.
    for section in sorted(profile.sections, key=lambda item: -len(item.text)):
        body = body.replace(SECTION_BULLET + section.text + "\n", "\n")
    allowed_skills = {written.lower() for written in skills_as_written(profile, profile.skills)}
    prefix, suffix = SKILLS_LINE.split("{skills}")
    found: list[str] = []
    for line in body.split("\n"):
        if line in fixed or line in copied:
            continue
        if line.startswith(prefix) and line.endswith(suffix):
            named = line[len(prefix) : len(line) - len(suffix)].split(", ")
            if all(item.lower() in allowed_skills for item in named):
                continue
        found.append(line)
    return tuple(found)
