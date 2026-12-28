"""Layer: domain.
Role: One job application and the status changes it allows.
Depends on: the standard library and domain.job_posting.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, replace
from datetime import datetime
from enum import Enum

from jobwatch_intake.domain.job_posting import JOB_ID_PATTERN

APPLICATION_ID_PATTERN = re.compile(r"^app-[0-9a-f]{12}$")

VALID_STATUSES: tuple[str, ...] = (
    "draft",
    "submitted",
    "interview",
    "rejected",
    "offer",
)


class ApplicationStatus(str, Enum):
    draft = "draft"
    submitted = "submitted"
    interview = "interview"
    rejected = "rejected"
    offer = "offer"


class InvalidApplication(Exception):
    """The application breaks a business rule. errors is a list of (field, reason)."""

    def __init__(self, errors: list[tuple[str, str]]):
        self.errors = errors
        super().__init__("; ".join(f"{field}: {message}" for field, message in errors))


class SubmitRequiresUserApproval(InvalidApplication):
    """Only the user's approve action may move an application to submitted."""


class IllegalTransition(InvalidApplication):
    """The requested status change is not allowed from the current status."""


# submitted is absent on purpose: only approve_submit may enter that status.
_TRANSITIONS: dict[ApplicationStatus, frozenset[ApplicationStatus]] = {
    ApplicationStatus.draft: frozenset(),
    ApplicationStatus.submitted: frozenset(
        {ApplicationStatus.interview, ApplicationStatus.rejected}
    ),
    ApplicationStatus.interview: frozenset(
        {ApplicationStatus.offer, ApplicationStatus.rejected}
    ),
    ApplicationStatus.offer: frozenset(),
    ApplicationStatus.rejected: frozenset(),
}


def make_application_id(job_id: str) -> str:
    """One application per posting: the same job_id always yields the same application id."""
    digest = hashlib.sha256(job_id.encode("utf-8")).hexdigest()[:12]
    return "app-" + digest


@dataclass(frozen=True)
class UserApproval:
    """Proof that a person approved submit. The review action is the only intended constructor."""

    application_id: str
    approved_at: datetime


@dataclass(frozen=True)
class Application:
    id: str
    job_id: str
    status: ApplicationStatus
    created_at: datetime
    updated_at: datetime

    def __post_init__(self) -> None:
        errors: list[tuple[str, str]] = []
        if not isinstance(self.id, str) or APPLICATION_ID_PATTERN.fullmatch(self.id) is None:
            errors.append(("id", "id must match ^app-[0-9a-f]{12}$"))
        if not isinstance(self.job_id, str) or JOB_ID_PATTERN.fullmatch(self.job_id) is None:
            errors.append(("job_id", "job_id must match ^job-[0-9a-f]{12}$"))
        if not isinstance(self.status, ApplicationStatus):
            errors.append(("status", "status must be draft, submitted, interview, rejected, or offer"))
        if not isinstance(self.created_at, datetime):
            errors.append(("created_at", "created_at must be a datetime"))
        if not isinstance(self.updated_at, datetime):
            errors.append(("updated_at", "updated_at must be a datetime"))
        if errors:
            raise InvalidApplication(errors)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Application):
            return NotImplemented
        return self.id == other.id

    def __hash__(self) -> int:
        return hash(self.id)

    @classmethod
    def create(cls, job_id: str, now: datetime) -> Application:
        return cls(
            id=make_application_id(job_id),
            job_id=job_id,
            status=ApplicationStatus.draft,
            created_at=now,
            updated_at=now,
        )

    def change_status(self, new_status: ApplicationStatus, now: datetime) -> Application:
        """Move to a tracker status. submitted is refused here even when the name is valid."""
        if new_status == ApplicationStatus.submitted:
            raise SubmitRequiresUserApproval(
                [("status", "submitted can only be set by the user's approve action")]
            )
        allowed = _TRANSITIONS[self.status]
        if new_status not in allowed:
            raise IllegalTransition(
                [
                    (
                        "status",
                        f"cannot change from {self.status.value} to {new_status.value}; "
                        f"allowed: {', '.join(VALID_STATUSES)}",
                    )
                ]
            )
        return replace(self, status=new_status, updated_at=now)

    def approve_submit(self, approval: UserApproval, now: datetime) -> Application:
        """The only domain path to submitted. The caller must pass a UserApproval."""
        if not isinstance(approval, UserApproval):
            raise SubmitRequiresUserApproval(
                [("status", "submitted can only be set by the user's approve action")]
            )
        if approval.application_id != self.id:
            raise SubmitRequiresUserApproval(
                [("approval", "approval is for a different application")]
            )
        if self.status != ApplicationStatus.draft:
            raise IllegalTransition(
                [("status", f"cannot submit from {self.status.value}; allowed: {', '.join(VALID_STATUSES)}")]
            )
        return replace(self, status=ApplicationStatus.submitted, updated_at=now)
