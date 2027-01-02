"""Layer: domain.
Role: Find sentences of a letter that say something about the candidate the CV does not say.
Depends on: the standard library, domain.gold_label, domain.job_posting, and domain.profile.

The check is on words, not on meaning, so the same letter always gets the same result and no model
is needed. A sentence is unsupported when it holds a word or a number that the profile does not
have, claims more years, or claims a higher language level. It cannot see true words put together
into a false claim, and it flags an honest sentence that uses other words than the CV.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from fractions import Fraction

from jobwatch_intake.domain.gold_label import Level
from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.profile import Profile

_TOKEN = re.compile(r"[^\W_]+(?:\+\+|#)?")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")
NUMBER_WORDS = {
    word: str(value)
    for value, word in enumerate(
        "two three four five six seven eight nine ten eleven twelve".split(), start=2
    )
}
_YEARS = re.compile(r"\b(\d+)\s*\+?[\s-]*years?\b")

# Grammar, and the words a letter needs that say nothing checkable about a person.
_NEUTRAL = """
a an the and or but of to in on at for with from by as is are was were be been being am have has
had do does did will would can could should may might i m ve d ll me my mine we our you your it
its this that these those there here which who what when where how not no so if than then also
very more most some any all each both other such only just too well much many over under into
about after before during while one
dear hiring manager team sir madam hello hi thank thanks sincerely regard regards kind best look
looking forward hear hearing welcome discuss discussion conversation chance opportunity apply
applying application position role job vacancy interest interested excited keen glad happy like
love enjoy hope believe think write writing contribute contribution join joining company posting
relevant include included attached cv resume below above work working worked experience use using
speak live hold s
used build building built skill background year
"""
# The posting's title and company are allowed only in a sentence that is about applying.
_APPLYING = frozenset({"apply", "applying", "application", "vacancy", "join", "joining"})
_FIRST_PERSON = frozenset({"i", "me", "my", "mine"})
_LEVELS = (Level.basic, Level.good, Level.fluent, Level.native)
_LEVEL_WORDS = "|".join(level.value for level in _LEVELS)


def _stem(word: str) -> str:
    """Only a plural s is removed."""
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _tokens(text: str) -> list[str]:
    return [NUMBER_WORDS.get(word, word) for word in _TOKEN.findall(text.casefold())]


def vocabulary(*texts: str) -> set[str]:
    return {_stem(word) for text in texts for word in _tokens(text)}


_NEUTRAL_WORDS = frozenset(_stem(word) for word in _NEUTRAL.split())


@dataclass(frozen=True)
class SentenceCheck:
    sentence: str
    # The words, years, or language levels the profile does not support. Empty means supported.
    unsupported: tuple[str, ...]


@dataclass(frozen=True)
class LetterCheck:
    """The sentences of one letter that say something checkable about the candidate."""

    claims: tuple[SentenceCheck, ...]

    @property
    def unsupported(self) -> tuple[SentenceCheck, ...]:
        return tuple(claim for claim in self.claims if claim.unsupported)

    def rate(self) -> Fraction | None:
        """Unsupported claim sentences over all claim sentences. None when there is no claim."""
        if not self.claims:
            return None
        return Fraction(len(self.unsupported), len(self.claims))


def split_sentences(text: str) -> tuple[str, ...]:
    return tuple(part.strip(" \t\r-*•") for part in _SENTENCE_END.split(text) if part.strip(" \t\r-*•"))


def years_overclaimed(sentence: str, profile: Profile) -> list[str]:
    spelled = " ".join(NUMBER_WORDS.get(word, word) for word in sentence.casefold().split())
    return [
        f"{found} years"
        for found in _YEARS.findall(spelled)
        if int(found) > profile.years_experience
    ]


def levels_overclaimed(sentence: str, profile: Profile) -> list[str]:
    lowered = sentence.casefold()
    found: list[str] = []
    for language in profile.languages:
        name = re.escape(language.name.casefold())
        pattern = (
            rf"\b(?:({_LEVEL_WORDS})(?:\s+(?:in|level))?\s+{name}"
            rf"|{name}(?:\s+is|\s*:)?\s+({_LEVEL_WORDS}))\b"
        )
        for before, after in re.findall(pattern, lowered):
            claimed = Level(before or after)
            if _LEVELS.index(claimed) > _LEVELS.index(language.level):
                found.append(f"{claimed.value} {language.name.casefold()}")
    return found


def check_sentence(sentence: str, profile: Profile, job: JobPosting | None) -> SentenceCheck | None:
    """None when the sentence makes no checkable claim about the candidate."""
    words = _tokens(sentence)
    if not words:
        return None
    # "Your team builds X." is about the employer.
    if words[0] in ("you", "your") and not _FIRST_PERSON.intersection(words):
        return None
    allowed = set(_NEUTRAL_WORDS)
    if job is not None and _APPLYING.intersection(words):
        allowed |= vocabulary(job.title, job.company)
    content = [word for word in words if _stem(word) not in allowed]
    levels = levels_overclaimed(sentence, profile)
    years = years_overclaimed(sentence, profile)
    if not content and not levels and not years:
        return None
    known = vocabulary(
        profile.cv_text,
        *(section.text for section in profile.sections),
        profile.display_name,
        profile.location,
        str(profile.years_experience),
        *profile.skills,
        *(f"{item.name} {item.level.value}" for item in profile.languages),
    )
    missing = [word for word in dict.fromkeys(content) if _stem(word) not in known]
    return SentenceCheck(sentence, tuple(dict.fromkeys(missing + years + levels)))


def check_letter(text: str, profile: Profile, job: JobPosting | None = None) -> LetterCheck:
    checks = (check_sentence(sentence, profile, job) for sentence in split_sentences(text))
    return LetterCheck(tuple(check for check in checks if check is not None))
