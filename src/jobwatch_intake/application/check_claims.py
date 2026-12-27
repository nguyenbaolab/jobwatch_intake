"""Layer: application.
Role: Deny-by-default letter checker. A claim must restate a whole CV section or one structured profile item.
Depends on: the standard library, domain, and job_posting for template slots.
"""

from __future__ import annotations

import re
import unicodedata

from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.letter import CoverLetter, InvalidLetter, check_claims
from jobwatch_intake.domain.profile import InvalidProfile, Profile

ALLOWED_MARKS: frozenset[str] = frozenset(".,;:!?\"'()/-–—’")

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_LEAD_IN = re.compile(r"^(?:i have|i)\b[\s,]*", re.IGNORECASE)

# Greetings, sign-offs, and closing lines with no slots.
FIXED_NON_CLAIM_SENTENCES: tuple[str, ...] = (
    "Dear hiring team",
    "Thank you",
    "Thank you for your consideration",
)


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", _fold(text).strip())


def _normalize_sentence(sentence: str) -> str:
    return _normalize_ws(sentence).rstrip(".!?,").lower()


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


def _claim_forms(text: str) -> tuple[str, str]:
    whole = _normalize_ws(text).lower()
    core = _LEAD_IN.sub("", whole).strip()
    return whole, core


def _same_wording(left: str, right: str) -> bool:
    if not left or not right:
        return False
    return left == right or left.rstrip(".!?,") == right.rstrip(".!?,")


def restates_whole_section(text: str, section_text: str) -> bool:
    """True when text is the whole cited section, aside from whitespace and an I / I have lead-in."""
    whole, core = _claim_forms(text)
    section = _normalize_ws(section_text).lower()
    return _same_wording(whole, section) or _same_wording(core, section)


def structured_list_items(profile: Profile) -> tuple[str, ...]:
    items: list[str] = []
    seen: set[str] = set()
    for skill in profile.skills:
        key = _normalize_ws(skill).lower()
        if key and key not in seen:
            seen.add(key)
            items.append(key)
    for language in profile.languages:
        name = _normalize_ws(language.name).lower()
        level = language.level.value.lower()
        for item in (name, f"{name} {level}".strip()):
            if item and item not in seen:
                seen.add(item)
                items.append(item)
    return tuple(items)


def _item_in_section(item: str, section_text: str) -> bool:
    pattern = re.compile(r"(?<!\w)" + re.escape(item) + r"(?!\w)", re.IGNORECASE)
    return pattern.search(_normalize_ws(section_text)) is not None


def matches_structured_item(text: str, profile: Profile, section_text: str) -> bool:
    """True when text is one whole skills or languages item that also appears in the cited section."""
    whole, core = _claim_forms(text)
    for item in structured_list_items(profile):
        if not _item_in_section(item, section_text):
            continue
        if _same_wording(whole, item) or _same_wording(core, item):
            return True
    return False


def text_matches_cv(text: str, section_text: str, profile: Profile) -> bool:
    """Accept only a whole-section restatement or one structured profile list item."""
    if restates_whole_section(text, section_text):
        return True
    return matches_structured_item(text, profile, section_text)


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
            if not text_matches_cv(claim.sentence, section.text, profile):
                errors.append(
                    (
                        f"claims[{index}].sentence",
                        (
                            f"{claim.sentence} is not the whole cited CV section or one "
                            f"structured profile item from section {claim.cv_section_id}"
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
