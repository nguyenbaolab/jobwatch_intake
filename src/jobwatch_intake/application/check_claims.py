"""Layer: application.
Role: Deny-by-default letter checker. Every sentence is a fixed template or a CV-backed claim.
Depends on: the standard library, domain, and job_posting for template slots.
"""

from __future__ import annotations

import re
import unicodedata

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
NEGATION_WORDS: frozenset[str] = frozenset(
    {
        "not",
        "no",
        "never",
        "without",
        "nor",
        "cannot",
        "cant",
        "n't",
    }
)
ALLOWED_MARKS: frozenset[str] = frozenset(".,;:!?\"'()/-–—")

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_TOKEN = re.compile(r"\w+", re.UNICODE)

# Greetings, sign-offs, and closing lines with no slots.
FIXED_NON_CLAIM_SENTENCES: tuple[str, ...] = (
    "Dear hiring team",
    "Thank you",
    "Thank you for your consideration",
)


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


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
    return tuple(_TOKEN.findall(_fold(text)))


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


def unchecked_marks(text: str, source: str) -> tuple[str, ...]:
    """Return symbols the checker cannot treat as words, unless the same mark is in the source."""
    source_marks = set(_fold(source))
    found: list[str] = []
    seen: set[str] = set()
    for char in _fold(text):
        if char.isspace() or char in ALLOWED_MARKS or char.isalnum() or char == "_":
            continue
        if char in source_marks or char in seen:
            continue
        found.append(char)
        seen.add(char)
    return tuple(found)


def _is_negation(token: str) -> bool:
    key = token.lower()
    return key in NEGATION_WORDS or key.endswith("n't")


def _polarities(word: str, text: str) -> tuple[bool, bool]:
    tokens = [item.lower() for item in _tokens(text)]
    target = word.lower()
    positive = False
    negative = False
    for index, token in enumerate(tokens):
        if token != target:
            continue
        window = tokens[max(0, index - 4) : index]
        if any(_is_negation(item) for item in window):
            negative = True
        else:
            positive = True
    return positive, negative


def polarity_mismatches(text: str, source: str) -> tuple[str, ...]:
    """Reject a claim that drops or invents a nearby negation from the cited section."""
    claim_tokens = {item.lower() for item in _tokens(text)}
    problems: list[str] = []
    for word in content_words(text):
        if _is_negation(word):
            continue
        claim_positive, claim_negative = _polarities(word, text)
        source_positive, source_negative = _polarities(word, source)
        if claim_positive and not source_positive:
            problems.append(word)
        elif claim_negative and not source_negative:
            problems.append(word)
        elif not claim_negative and source_negative and not source_positive:
            problems.append(word)
        elif "not" in claim_tokens and source_negative and word.lower() not in {
            item.lower() for item in problems
        }:
            continue
    return tuple(problems)


def uncovered_content_words(text: str, source: str) -> tuple[str, ...]:
    allowed = {token.lower() for token in _tokens(source)}
    missing = [word for word in content_words(text) if word.lower() not in allowed]
    missing.extend(unchecked_marks(text, source))
    missing.extend(polarity_mismatches(text, source))
    # Keep order, drop duplicates.
    seen: set[str] = set()
    unique: list[str] = []
    for item in missing:
        key = item.lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return tuple(unique)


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
