"""Layer: domain.
Role: A cover-letter draft whose claims point at CV sections and quote the CV.
Depends on: the standard library, domain.job_posting, and domain.profile.
"""

from __future__ import annotations

from dataclasses import dataclass

from jobwatch_intake.domain.job_posting import JOB_ID_PATTERN
from jobwatch_intake.domain.profile import SECTION_ID_PATTERN, InvalidProfile, Profile


class InvalidLetter(Exception):
    """The letter breaks a business rule. errors is a list of (field, reason)."""

    def __init__(self, errors: list[tuple[str, str]]):
        self.errors = errors
        super().__init__("; ".join(f"{field}: {message}" for field, message in errors))


@dataclass(frozen=True)
class LetterClaim:
    sentence: str
    cv_section_id: str
    quote: str

    def __post_init__(self) -> None:
        sentence = self.sentence.strip() if isinstance(self.sentence, str) else self.sentence
        quote = self.quote.strip() if isinstance(self.quote, str) else self.quote
        object.__setattr__(self, "sentence", sentence)
        object.__setattr__(self, "quote", quote)
        errors: list[tuple[str, str]] = []
        if not isinstance(sentence, str) or sentence == "":
            errors.append(("sentence", "sentence must not be empty"))
        if not isinstance(self.cv_section_id, str) or SECTION_ID_PATTERN.fullmatch(self.cv_section_id) is None:
            errors.append(("cv_section_id", "cv_section_id must match ^cv-[a-z0-9-]{2,40}$"))
        if not isinstance(quote, str) or quote == "":
            errors.append(("quote", "a claim must include a quote from the CV"))
        if errors:
            raise InvalidLetter(errors)


@dataclass(frozen=True)
class CoverLetter:
    job_id: str
    body: str
    claims: tuple[LetterClaim, ...]

    def __post_init__(self) -> None:
        body = self.body.replace("\r\n", "\n").strip() if isinstance(self.body, str) else self.body
        claims = tuple(self.claims)
        object.__setattr__(self, "body", body)
        object.__setattr__(self, "claims", claims)
        errors: list[tuple[str, str]] = []
        if not isinstance(self.job_id, str) or JOB_ID_PATTERN.fullmatch(self.job_id) is None:
            errors.append(("job_id", "job_id must match ^job-[0-9a-f]{12}$"))
        if not isinstance(body, str) or body == "":
            errors.append(("body", "letter body must not be empty"))
        if not claims:
            errors.append(("claims", "at least one claim is required"))
        for index, claim in enumerate(claims):
            if not isinstance(claim, LetterClaim):
                errors.append((f"claims[{index}]", "each claim must be a LetterClaim"))
        if errors:
            raise InvalidLetter(errors)

    @classmethod
    def create(
        cls,
        job_id: str,
        body: str,
        claims: tuple[LetterClaim, ...],
        profile: Profile | None,
    ) -> CoverLetter:
        if profile is None:
            raise InvalidLetter([("profile", "a letter is not created without a CV")])
        letter = cls(job_id=job_id, body=body, claims=claims)
        check_claims(letter, profile)
        return letter


@dataclass(frozen=True)
class CvSuggestion:
    section_id: str
    advice: str

    def __post_init__(self) -> None:
        advice = self.advice.strip() if isinstance(self.advice, str) else self.advice
        object.__setattr__(self, "advice", advice)
        errors: list[tuple[str, str]] = []
        if not isinstance(self.section_id, str) or SECTION_ID_PATTERN.fullmatch(self.section_id) is None:
            errors.append(("section_id", "section_id must match ^cv-[a-z0-9-]{2,40}$"))
        if not isinstance(advice, str) or advice == "":
            errors.append(("advice", "advice must not be empty"))
        if errors:
            raise InvalidLetter(errors)


def check_claims(letter: CoverLetter, profile: Profile | None) -> None:
    """Reject a letter whose claims cannot be traced to the CV."""
    if profile is None:
        raise InvalidLetter([("profile", "a letter is not created without a CV")])
    errors: list[tuple[str, str]] = []
    for index, claim in enumerate(letter.claims):
        try:
            section = profile.section(claim.cv_section_id)
        except InvalidProfile:
            errors.append((f"claims[{index}].cv_section_id", f"section {claim.cv_section_id} does not exist"))
            continue
        if claim.quote not in profile.cv_text:
            errors.append((f"claims[{index}].quote", "quote must be a verbatim substring of the CV"))
        elif claim.quote not in section.text:
            errors.append(
                (f"claims[{index}].quote", "quote must be a verbatim substring of the named CV section")
            )
        if claim.sentence not in letter.body:
            errors.append((f"claims[{index}].sentence", "claim sentence must appear in the letter body"))
    if errors:
        raise InvalidLetter(errors)
