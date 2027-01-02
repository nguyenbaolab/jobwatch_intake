"""Layer: domain.
Role: Check the letter paragraphs a model wrote against the CV lines each sentence says it rests on.
Depends on: the standard library, domain.fabrication, domain.profile, and domain.skill_guard.

A sentence may use a fixed set of connecting words that state nothing about a person, plus the words
and numbers of the CV lines it cites. The check is on words, not on meaning: true words can still be
put together into a claim the CV does not make, which is why the person reads and edits the letter.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Mapping

from jobwatch_intake.domain.fabrication import (
    NUMBER_WORDS,
    levels_overclaimed,
    vocabulary,
    years_overclaimed,
)
from jobwatch_intake.domain.profile import Profile
from jobwatch_intake.domain.skill_guard import readable, unsupported_skills

MAX_SENTENCES = 14
MAX_PROSE_CHARS = 2_500

# The only words a sentence may use that are not in the CV lines it cites. Nothing here names a
# skill, a duty, a result, an amount, a length of time, or a level.
CONNECTING_WORDS = """
a an the and or but so also as at by for from in into of on to with about during while through after
before i my me we our you your it its this that these those which who where when what how there here
am is are was were be been being have has had do does did can could would will may might
posting role position job team company work working worked experience use used using apply applying
application ask asks asked need needs look looks looking require requires required requirement
requirements mention mentions list lists seek seeks include includes match matches matching meet
meets fit fits relate relates relevant align aligns show shows reflect reflects describe describes
cover covers cv background skill contribute contribution join discuss discussion conversation chance
opportunity welcome glad happy interested interest keen like enjoy hope forward hear hearing bring
thank thanks both each all some
"""
_CONNECTING = frozenset(vocabulary(CONNECTING_WORDS))
# A CV line with one of these says what the person lacks or only wants, so no claim may rest on it.
_NOT_A_CLAIM = re.compile(
    r"\b(?:not|no|never|none|nor|without|lack|lacks|lacking|learn|learning|want|wants|wish|hope|hoping|"
    r"plan|planning|would like|interested in)\b|n['’]t\b",
    re.IGNORECASE,
)
_NUMBER = re.compile(r"[$€£]?\s?\d+(?:[.,:]\d+)*(?:\s?%|\+|\s?[km]\b)?", re.IGNORECASE)


@dataclass(frozen=True)
class Sentence:
    """One sentence of a written letter and the ids of the CV lines it rests on."""

    text: str
    lines: tuple[str, ...] = ()


@dataclass(frozen=True)
class Evidence:
    """One CV line and the title of its section."""

    text: str
    title: str


def clean(text: str) -> str:
    """One line, without characters a person does not see."""
    return " ".join(readable(text).split())


def _numbers(text: str) -> set[str]:
    spelled = " ".join(NUMBER_WORDS.get(word.casefold(), word) for word in text.split())
    return {"".join(found.split()).casefold() for found in _NUMBER.findall(spelled)}


def _sentence_problems(
    sentence: Sentence, units: Mapping[str, Evidence], profile: Profile
) -> list[str]:
    text = clean(sentence.text)
    if not text or any(char in text for char in "[]<>{}"):
        return ["a sentence is empty or holds a placeholder"]
    if any(line not in units for line in sentence.lines):
        return ["a sentence cites a CV line that does not exist"]
    cited = [units[line] for line in dict.fromkeys(sentence.lines)]
    found: list[str] = []
    if any(_NOT_A_CLAIM.search(f"{item.title}\n{item.text}") for item in cited):
        found.append("a sentence rests on a CV line about something you lack or want to learn")
    evidence = "\n".join(f"{item.title}\n{item.text}" for item in cited)
    known = vocabulary(evidence) | _CONNECTING
    unknown = sorted(vocabulary(text) - known)
    if unknown:
        found.append(f"words not in the cited CV lines: {', '.join(unknown[:6])}")
    if _numbers(text) - _numbers(evidence):
        found.append("a number is not in the cited CV lines")
    found += [f"claims {item}" for item in years_overclaimed(text, profile)]
    found += [f"claims {item}" for item in levels_overclaimed(text, profile)]
    skills = unsupported_skills(text, profile.skills)
    if skills:
        found.append(f"skills not on your profile: {', '.join(skills)}")
    return found


def check_prose(
    paragraphs: tuple[tuple[Sentence, ...], ...],
    units: Mapping[str, Evidence],
    profile: Profile,
) -> tuple[str, ...]:
    """Why the paragraphs cannot be used, each reason once. Empty means they passed."""
    sentences = [sentence for paragraph in paragraphs for sentence in paragraph]
    if not sentences:
        return ("no letter was written",)
    if len(sentences) > MAX_SENTENCES or sum(len(item.text) for item in sentences) > MAX_PROSE_CHARS:
        return ("the letter is too long",)
    if not any(sentence.lines for sentence in sentences):
        return ("no sentence rests on a CV line",)
    found = [
        problem
        for sentence in sentences
        for problem in _sentence_problems(sentence, units, profile)
    ]
    return tuple(dict.fromkeys(found))
