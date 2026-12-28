"""Layer: domain.
Role: A short summary of one saved posting.
Depends on: the standard library and domain.job_posting.
"""

from __future__ import annotations

from dataclasses import dataclass

from jobwatch_intake.domain.job_posting import JOB_ID_PATTERN


class InvalidSummary(Exception):
    """The summary breaks a business rule. errors is a list of (field, reason)."""

    def __init__(self, errors: list[tuple[str, str]]):
        self.errors = errors
        super().__init__("; ".join(f"{field}: {message}" for field, message in errors))


@dataclass(frozen=True)
class JobSummary:
    job_id: str
    text: str

    def __post_init__(self) -> None:
        text = self.text.replace("\r\n", "\n").strip() if isinstance(self.text, str) else self.text
        object.__setattr__(self, "text", text)
        errors: list[tuple[str, str]] = []
        if not isinstance(self.job_id, str) or JOB_ID_PATTERN.fullmatch(self.job_id) is None:
            errors.append(("job_id", "job_id must match ^job-[0-9a-f]{12}$"))
        if not isinstance(text, str) or text == "":
            errors.append(("text", "summary text must not be empty"))
        if errors:
            raise InvalidSummary(errors)
