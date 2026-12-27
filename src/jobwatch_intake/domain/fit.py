"""Layer: domain.
Role: Fit reasons that must quote the saved posting verbatim.
Depends on: the standard library and domain.job_posting.
"""

from __future__ import annotations

from dataclasses import dataclass

from jobwatch_intake.domain.job_posting import JOB_ID_PATTERN


class InvalidFit(Exception):
    """The fit assessment breaks a business rule. errors is a list of (field, reason)."""

    def __init__(self, errors: list[tuple[str, str]]):
        self.errors = errors
        super().__init__("; ".join(f"{field}: {message}" for field, message in errors))


@dataclass(frozen=True)
class FitReason:
    statement: str
    quote: str

    def __post_init__(self) -> None:
        statement = self.statement.strip() if isinstance(self.statement, str) else self.statement
        quote = self.quote.strip() if isinstance(self.quote, str) else self.quote
        object.__setattr__(self, "statement", statement)
        object.__setattr__(self, "quote", quote)
        errors: list[tuple[str, str]] = []
        if not isinstance(statement, str) or statement == "":
            errors.append(("statement", "statement must not be empty"))
        if not isinstance(quote, str) or quote == "":
            errors.append(("quote", "a reason must include a quote from the posting"))
        if errors:
            raise InvalidFit(errors)


@dataclass(frozen=True)
class FitAssessment:
    """Fit of one posting to one profile. score stays optional until a formula is chosen."""

    job_id: str
    reasons: tuple[FitReason, ...]
    score: int | None = None

    def __post_init__(self) -> None:
        reasons = tuple(self.reasons)
        object.__setattr__(self, "reasons", reasons)
        errors: list[tuple[str, str]] = []
        if not isinstance(self.job_id, str) or JOB_ID_PATTERN.fullmatch(self.job_id) is None:
            errors.append(("job_id", "job_id must match ^job-[0-9a-f]{12}$"))
        if not reasons:
            errors.append(("reasons", "at least one reason is required"))
        for index, reason in enumerate(reasons):
            if not isinstance(reason, FitReason):
                errors.append((f"reasons[{index}]", "each reason must be a FitReason"))
        score = self.score
        if score is not None and (
            isinstance(score, bool) or not isinstance(score, int) or score < 0 or score > 100
        ):
            errors.append(("score", "score must be from 0 to 100 when present"))
        if errors:
            raise InvalidFit(errors)

    @classmethod
    def create(
        cls,
        job_id: str,
        job_text: str,
        reasons: tuple[FitReason, ...],
        score: int | None = None,
    ) -> FitAssessment:
        assessment = cls(job_id=job_id, reasons=reasons, score=score)
        errors: list[tuple[str, str]] = []
        if not isinstance(job_text, str):
            errors.append(("job_text", "job_text must be a string"))
        else:
            for index, reason in enumerate(assessment.reasons):
                if reason.quote not in job_text:
                    errors.append(
                        (f"reasons[{index}].quote", "quote must be a verbatim substring of the job text")
                    )
        if errors:
            raise InvalidFit(errors)
        return assessment
