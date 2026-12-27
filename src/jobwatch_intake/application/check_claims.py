"""Layer: application.
Role: Deny-by-default letter checker. Every sentence is a fixed template or a CV-backed claim.
Depends on: the standard library, domain, and job_posting for template slots.
"""

from __future__ import annotations

import re

from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.letter import CoverLetter, InvalidLetter, check_claims
from jobwatch_intake.domain.profile import InvalidProfile, Profile

# Small fixed lists. Anything else is a content word and must appear in the cited CV section.
FUNCTION_WORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "the",
        "and",
        "or",
        "of",
        "to",
        "for",
        "with",
        "at",
        "from",
        "in",
        "on",
        "by",
        "as",
        "i",
        "my",
        "me",
    }
)
NEUTRAL_VERBS: frozenset[str] = frozenset(
    {
        "have",
        "has",
        "had",
        "am",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "used",
        "use",
        "using",
        "hold",
        "holds",
        "held",
    }
)

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_TOKEN = re.compile(r"[A-Za-z0-9]+")

# Greetings, sign-offs, and closing lines with no slots.
FIXED_NON_CLAIM_SENTENCES: tuple[str, ...] = (
    "Dear hiring team",
    "Thank you",
    "Thank you for your consideration",
)


def _normalize_sentence(sentence: str) -> str:
    text = re.sub(r"\s+", " ", sentence.strip())
    return text.rstrip(".!?,").lower()


def split_letter_sentences(body: str) -> tuple[str, ...]:
    """Split on blank lines first so a greeting comma does not glue onto the next sentence."""
    found: list[str] = []
    for line in body.replace("\r\n", "\n").split("\n"):
        line = line.strip()
        if not line:
            continue
        found.extend(part.strip() for part in _SENTENCE_SPLIT.split(line) if part.strip())
    return tuple(found)


def allowed_non_claim_sentences(job: JobPosting | None) -> frozenset[str]:
    allowed = {_normalize_sentence(item) for item in FIXED_NON_CLAIM_SENTENCES}
    if job is None:
        return frozenset(allowed)
    title = job.title.strip()
    company = job.company.strip()
    slotted = (
        f"I am writing to apply for the {title} role",
        f"I am writing to apply for the {title} position at {company}",
        f"I am interested in the {title} role at {company}",
    )
    allowed.update(_normalize_sentence(item) for item in slotted)
    return frozenset(allowed)


def _tokens(text: str) -> tuple[str, ...]:
    return tuple(_TOKEN.findall(text))


def content_words(text: str) -> tuple[str, ...]:
    kept: list[str] = []
    seen: set[str] = set()
    for token in _tokens(text):
        key = token.lower()
        if key in FUNCTION_WORDS or key in NEUTRAL_VERBS or key in seen:
            continue
        kept.append(token)
        seen.add(key)
    return tuple(kept)


def uncovered_content_words(text: str, source: str) -> tuple[str, ...]:
    allowed = {token.lower() for token in _tokens(source)}
    return tuple(word for word in content_words(text) if word.lower() not in allowed)


def assert_text_covered_by_section(text: str, section_text: str, field: str) -> None:
    missing = uncovered_content_words(text, section_text)
    if missing:
        raise InvalidLetter(
            [(field, f"{', '.join(missing)} is not covered by the cited CV section")]
        )


class StrictClaimChecker:
    """Deny-by-default checker. It never reads an LLM self-report."""

    def check(
        self,
        letter: CoverLetter,
        profile: Profile | None,
        job: JobPosting | None = None,
    ) -> None:
        if profile is None:
            raise InvalidLetter([("profile", "a letter is not created without a CV")])
        check_claims(letter, profile)
        errors: list[tuple[str, str]] = []
        templates = allowed_non_claim_sentences(job)

        for index, claim in enumerate(letter.claims):
            try:
                section = profile.section(claim.cv_section_id)
            except InvalidProfile:
                continue
            missing = uncovered_content_words(claim.sentence, section.text)
            if missing:
                errors.append(
                    (
                        f"claims[{index}].sentence",
                        f"{', '.join(missing)} is not covered by section {claim.cv_section_id}",
                    )
                )

        declared = {claim.sentence.strip() for claim in letter.claims}
        for sentence in split_letter_sentences(letter.body):
            if _normalize_sentence(sentence) in templates:
                continue
            if sentence in declared or sentence.rstrip(".!?") in declared:
                continue
            # A declared claim may omit the final period; compare normalised forms too.
            normalised = _normalize_sentence(sentence)
            if any(_normalize_sentence(item) == normalised for item in declared):
                continue
            errors.append(("body", f"sentence is not a permitted template or declared claim: {sentence}"))

        if errors:
            raise InvalidLetter(errors)


def letter_is_approvable(
    letter: CoverLetter,
    profile: Profile | None,
    job: JobPosting | None = None,
) -> bool:
    """A draft may be approved only after the deny-by-default checker accepts every sentence."""
    try:
        StrictClaimChecker().check(letter, profile, job)
    except InvalidLetter:
        return False
    return True
