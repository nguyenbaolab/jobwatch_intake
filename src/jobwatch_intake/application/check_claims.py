"""Layer: application.
Role: Deny-by-default letter checker. A claim must restate a CV unit or a clean contiguous span.
Depends on: the standard library, domain, and job_posting for template slots.
"""

from __future__ import annotations

import re
import unicodedata

from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.letter import CoverLetter, InvalidLetter, check_claims
from jobwatch_intake.domain.profile import InvalidProfile, Profile

# Small fixed lists. CV-suggestion after-text still uses lexical coverage.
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
LIMITATION_WORDS: frozenset[str] = frozenset(
    {
        "not",
        "never",
        "no",
        "without",
        "nor",
        "cannot",
        "lack",
        "only",
        "basic",
        "learning",
    }
)
ALLOWED_MARKS: frozenset[str] = frozenset(".,;:!?\"'()/-–—’")

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_TOKEN = re.compile(r"\w+(?:['’]\w+)*", re.UNICODE)
_CONTRACTION = re.compile(r"\w+['’]\w+", re.UNICODE)
_LIST_PREFIX = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")
_LEAD_IN = re.compile(r"^(?:i have|i)\b[\s,]*", re.IGNORECASE)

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


def uncovered_content_words(text: str, source: str) -> tuple[str, ...]:
    """Lexical coverage used by CV suggestions. Letter claims use the structural checker."""
    allowed = {token.lower() for token in _tokens(source)}
    missing = [word for word in content_words(text) if word.lower() not in allowed]
    missing.extend(unchecked_marks(text, source))
    seen: set[str] = set()
    unique: list[str] = []
    for item in missing:
        key = item.lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return tuple(unique)


def _strip_list_prefix(text: str) -> str:
    return _LIST_PREFIX.sub("", text).strip()


def cv_units(section_text: str) -> tuple[str, ...]:
    """Return CV sentences and list entries that a claim may restate or span."""
    found: list[str] = []
    seen: set[str] = set()
    for raw_line in section_text.replace("\r\n", "\n").split("\n"):
        line = _strip_list_prefix(raw_line)
        if not line:
            continue
        pieces = [line]
        pieces.extend(part.strip() for part in _SENTENCE_SPLIT.split(line) if part.strip())
        for piece in pieces:
            cleaned = _strip_list_prefix(piece)
            key = _normalize_sentence(cleaned)
            if not key or key in seen:
                continue
            seen.add(key)
            found.append(cleaned)
    return tuple(found)


def _claim_core(sentence: str) -> str:
    text = _normalize_sentence(_fold(sentence))
    return _LEAD_IN.sub("", text).strip()


def restates_cv_unit(sentence: str, unit: str) -> bool:
    """True when the claim equals one CV sentence or list entry, aside from I / I have."""
    core = _claim_core(sentence)
    target = _normalize_sentence(_fold(unit))
    if not core or not target:
        return False
    return core == target or _normalize_sentence(_fold(sentence)) == target


def unit_has_negation_or_limitation(unit: str) -> bool:
    """A span may be taken only from a unit that carries no negation or limitation."""
    folded = _fold(unit)
    if _CONTRACTION.search(folded):
        return True
    tokens = [item.lower() for item in _tokens(folded)]
    if any(token in LIMITATION_WORDS for token in tokens):
        return True
    return any(
        tokens[index] == "want" and tokens[index + 1] == "to" for index in range(len(tokens) - 1)
    )


def _is_contiguous_span(needle: tuple[str, ...], haystack: tuple[str, ...]) -> bool:
    if not needle or len(needle) > len(haystack):
        return False
    last = len(haystack) - len(needle) + 1
    lowered_needle = tuple(item.lower() for item in needle)
    lowered_hay = tuple(item.lower() for item in haystack)
    return any(
        lowered_hay[index : index + len(needle)] == lowered_needle for index in range(last)
    )


def claim_is_contiguous_span(sentence: str, unit: str) -> bool:
    if unit_has_negation_or_limitation(unit):
        return False
    core_tokens = _tokens(_claim_core(sentence) or sentence)
    return _is_contiguous_span(core_tokens, _tokens(unit))


def claim_matches_section(sentence: str, section_text: str) -> bool:
    """Accept a restatement of one CV unit, or a contiguous span of a clean unit."""
    for unit in cv_units(section_text):
        if restates_cv_unit(sentence, unit):
            return True
        if claim_is_contiguous_span(sentence, unit):
            return True
    return False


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
            marks = unchecked_marks(claim.sentence, section.text)
            if marks:
                errors.append(
                    (
                        f"claims[{index}].sentence",
                        f"{', '.join(marks)} is not covered by section {claim.cv_section_id}",
                    )
                )
                continue
            if not claim_matches_section(claim.sentence, section.text):
                errors.append(
                    (
                        f"claims[{index}].sentence",
                        (
                            f"{claim.sentence} is not a restatement or contiguous span of "
                            f"section {claim.cv_section_id}"
                        ),
                    )
                )

        declared = {claim.sentence.strip() for claim in letter.claims}
        for sentence in split_letter_sentences(letter.body):
            if _normalize_sentence(sentence) in templates:
                continue
            if sentence in declared or sentence.rstrip(".!?") in declared:
                continue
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
