"""Layer: application.
Role: Trace every applicant claim in a letter to a CV section, using code rather than the LLM.
Depends on: the standard library and domain.
"""

from __future__ import annotations

import re

from jobwatch_intake.domain.letter import CoverLetter, InvalidLetter, check_claims
from jobwatch_intake.domain.profile import Profile

# Skills the checker can recognise even when they are absent from the CV.
WATCHED_SKILLS: tuple[str, ...] = (
    "python",
    "sql",
    "airflow",
    "java",
    "spring",
    "kubernetes",
    "azure",
    "aws",
    "gcp",
    "docker",
    "spark",
    "scala",
    "javascript",
    "typescript",
    "react",
    "kotlin",
    "terraform",
    "hadoop",
    "kafka",
    "postgres",
    "postgresql",
    "mysql",
    "linux",
    "git",
)

DEGREE_TERMS: tuple[str, ...] = (
    "bsc",
    "msc",
    "phd",
    "mba",
    "bachelor",
    "master",
    "doctorate",
    "computer science",
    "information systems",
)

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_FIRST_PERSON = re.compile(r"\b(i|i'm|i've|i'd|my|me)\b", re.IGNORECASE)
_NUMBER = re.compile(r"\b\d+\b")
_AT_ORG = re.compile(
    r"\bat\s+([A-Z][A-Za-z0-9&.-]*(?:\s+[A-Z][A-Za-z0-9&.-]*)*(?:\s+(?:Oy|Inc|Ltd|Labs))?)"
)
_FROM_ORG = re.compile(
    r"\bfrom\s+([A-Z][A-Za-z0-9&.-]*(?:\s+[A-Z][A-Za-z0-9&.-]*)*(?:\s+(?:Oy|Inc|Ltd|University|Labs))?)"
)
_OY_ORG = re.compile(r"\b([A-Z][A-Za-z0-9&.-]+(?:\s+[A-Z][A-Za-z0-9&.-]+)*\s+Oy)\b")
_UNIVERSITY = re.compile(r"\b([A-Z][A-Za-z0-9&.-]+(?:\s+[A-Z][A-Za-z0-9&.-]+)*\s+University)\b")


def _contains_term(haystack: str, term: str) -> bool:
    return _matched_term(haystack, term) is not None


def _matched_term(haystack: str, term: str) -> str | None:
    if " " in term:
        index = haystack.lower().find(term.lower())
        if index < 0:
            return None
        return haystack[index : index + len(term)]
    match = re.search(rf"\b{re.escape(term)}\b", haystack, flags=re.IGNORECASE)
    if match is None:
        return None
    return match.group(0)


def _skill_lexicon(profile: Profile) -> tuple[str, ...]:
    seen: list[str] = []
    for skill in (*profile.skills, *WATCHED_SKILLS):
        key = skill.lower()
        if key not in seen:
            seen.append(key)
    return tuple(seen)


def _support_tokens(sentence: str, profile: Profile) -> list[str]:
    tokens: list[str] = []
    for match in _NUMBER.finditer(sentence):
        tokens.append(match.group(0))
    for skill in _skill_lexicon(profile):
        found = _matched_term(sentence, skill)
        if found is not None:
            tokens.append(found)
    for language in profile.languages:
        found = _matched_term(sentence, language.name)
        if found is not None:
            tokens.append(found)
    for term in DEGREE_TERMS:
        found = _matched_term(sentence, term)
        if found is not None:
            tokens.append(found)
    for pattern in (_AT_ORG, _FROM_ORG, _OY_ORG, _UNIVERSITY):
        for match in pattern.finditer(sentence):
            tokens.append(match.group(1).strip())
    # Keep order, drop duplicates that only differ by case.
    unique: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        key = token.lower()
        if key not in seen:
            unique.append(token)
            seen.add(key)
    return unique


def _is_applicant_claim(sentence: str, profile: Profile) -> bool:
    if _FIRST_PERSON.search(sentence) is None:
        return False
    return bool(_support_tokens(sentence, profile))


def _split_sentences(body: str) -> tuple[str, ...]:
    parts = [part.strip() for part in _SENTENCE_SPLIT.split(body.replace("\n", " ")) if part.strip()]
    return tuple(parts)


def _listed_sentences(letter: CoverLetter) -> tuple[str, ...]:
    return tuple(claim.sentence.strip() for claim in letter.claims)


class StrictClaimChecker:
    """Code checker for the no-fabrication rule. It never reads an LLM self-report."""

    def check(self, letter: CoverLetter, profile: Profile | None) -> None:
        if profile is None:
            raise InvalidLetter([("profile", "a letter is not created without a CV")])
        check_claims(letter, profile)
        errors: list[tuple[str, str]] = []
        listed = _listed_sentences(letter)

        for index, claim in enumerate(letter.claims):
            try:
                section = profile.section(claim.cv_section_id)
            except Exception:
                continue
            for token in _support_tokens(claim.sentence, profile):
                if not _contains_term(section.text, token) and not _contains_term(claim.quote, token):
                    errors.append(
                        (
                            f"claims[{index}].sentence",
                            f"{token} is not supported by section {claim.cv_section_id}",
                        )
                    )

        for sentence in _split_sentences(letter.body):
            if not _is_applicant_claim(sentence, profile):
                continue
            if any(sentence == item or item in sentence for item in listed):
                continue
            errors.append(("body", f"applicant claim is not listed: {sentence}"))

        if errors:
            raise InvalidLetter(errors)


def letter_is_approvable(letter: CoverLetter, profile: Profile | None) -> bool:
    """A draft may be approved only after the code checker accepts every claim."""
    try:
        StrictClaimChecker().check(letter, profile)
    except InvalidLetter:
        return False
    return True
