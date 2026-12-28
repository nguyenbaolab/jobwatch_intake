"""Layer: domain.
Role: Keep a model's evidence quote only when the words really are in the posting.
Depends on: the standard library.

A quote is matched word for word, ignoring letter case and the amount of white space. There is no
fuzzy matching: a near miss is treated as no evidence. What is returned is the posting's own text.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Sequence

SKILL_PREFIX = "skill:"
# A letter, a digit, or an accent that belongs to the letter before it.
_INSIDE_WORD = r"[\w\u0300-\u036f]"


@dataclass(frozen=True)
class Evidence:
    """The posting words an extractor points to for one requirement.

    requirement is "skill:<name>" or the name of a field of the extraction, such as "finnish".
    """

    requirement: str
    quote: str


def skill_requirement(skill: str) -> str:
    return SKILL_PREFIX + skill.strip().lower()


def locate_quote(job_text: str, quote: str) -> str | None:
    """The span of job_text that matches quote, or None when the posting does not say it."""
    if not isinstance(quote, str) or not any(char.isalnum() for char in quote):
        return None
    # A posting may store an accented letter as one character or as two; try the quote both ways.
    for form in ("NFC", "NFD"):
        words = unicodedata.normalize(form, quote).split()
        pattern = r"\s+".join(map(re.escape, words))
        # A match must not start or end in the middle of a word: "java" is not in "JavaScript".
        if re.match(_INSIDE_WORD, words[0][0]):
            pattern = f"(?<!{_INSIDE_WORD})" + pattern
        if re.match(_INSIDE_WORD, words[-1][-1]):
            pattern += f"(?!{_INSIDE_WORD})"
        match = re.search(pattern, job_text, re.IGNORECASE)
        if match is not None:
            return match.group(0)
    return None


def verified_evidence(job_text: str, items: Sequence[Evidence]) -> tuple[Evidence, ...]:
    """The evidence that is in the posting, in the posting's own words. The rest is dropped."""
    found: dict[str, Evidence] = {}
    for item in items:
        span = locate_quote(job_text, item.quote)
        if span is not None:
            found.setdefault(item.requirement, Evidence(item.requirement, span))
    return tuple(found.values())
