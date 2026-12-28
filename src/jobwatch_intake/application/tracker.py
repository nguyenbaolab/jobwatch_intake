"""Layer: application.
Role: Open an application, change tracker status, and submit only after user approval.
Depends on: domain and the ports.
"""

from __future__ import annotations

from dataclasses import dataclass

from jobwatch_intake.application.audit import (
    LOCAL_ACTOR,
    STATUS_CHANGE,
    UPDATE_APPLICATION,
    AuditEntry,
    AuditLog,
)
from jobwatch_intake.application.idempotency import replay_or_run
from jobwatch_intake.application.ports import (
    ApplicationRepository,
    Clock,
    IdempotencyStore,
    JobRepository,
)

def _audit(
    audit: AuditLog | None,
    actor: str,
    at,
    application_id: str,
    from_status: str,
    to_status: str,
    action: str = STATUS_CHANGE,
) -> None:
    if audit is None:
        return
    audit.append(
        AuditEntry(
            actor=actor,
            at=at,
            application_id=application_id,
            from_status=from_status,
            to_status=to_status,
            action=action,
        )
    )


from jobwatch_intake.domain.application import (
    Application,
    ApplicationStatus,
    InvalidApplication,
    SubmitRequiresUserApproval,
    UserApproval,
)


class ApplicationNotFound(Exception):
    """No application exists for the given id."""


class JobNotFound(Exception):
    """No saved posting exists for the given job id."""


@dataclass(frozen=True)
class TrackerResult:
    application_id: str
    job_id: str
    status: str
    updated_at: str
    replayed: bool = False


def _result(application: Application, replayed: bool = False) -> TrackerResult:
    return TrackerResult(
        application_id=application.id,
        job_id=application.job_id,
        status=application.status.value,
        updated_at=application.updated_at.isoformat(),
        replayed=replayed,
    )


def _from_record(record: dict[str, str], replayed: bool) -> TrackerResult:
    return TrackerResult(
        application_id=record["application_id"],
        job_id=record["job_id"],
        status=record["status"],
        updated_at=record["updated_at"],
        replayed=replayed,
    )


def _as_record(result: TrackerResult) -> dict[str, str]:
    return {
        "application_id": result.application_id,
        "job_id": result.job_id,
        "status": result.status,
        "updated_at": result.updated_at,
    }


class OpenApplication:
    def __init__(
        self,
        applications: ApplicationRepository,
        jobs: JobRepository,
        clock: Clock,
        audit: AuditLog | None = None,
        actor: str = LOCAL_ACTOR,
    ):
        self._applications = applications
        self._jobs = jobs
        self._clock = clock
        self._audit = audit
        self._actor = actor

    def execute(self, job_id: str) -> TrackerResult:
        if self._jobs.get(job_id) is None:
            raise JobNotFound(f"job {job_id} does not exist")
        existing = self._applications.get_by_job(job_id)
        if existing is not None:
            return _result(existing, replayed=True)
        now = self._clock.now()
        application = Application.create(job_id, now)
        self._applications.save(application)
        _audit(self._audit, self._actor, now, application.id, "", "draft")
        return _result(application)


class UpdateApplication:
    """Tracker status change. submitted is refused here; use ApproveSubmit."""

    def __init__(
        self,
        applications: ApplicationRepository,
        idempotency: IdempotencyStore,
        clock: Clock,
        audit: AuditLog | None = None,
        actor: str = LOCAL_ACTOR,
    ):
        self._applications = applications
        self._idempotency = idempotency
        self._clock = clock
        self._audit = audit
        self._actor = actor

    def execute(
        self, application_id: str, new_status: str, idempotency_key: str
    ) -> TrackerResult:
        payload = {
            "action": "update",
            "application_id": application_id,
            "new_status": new_status,
        }

        def run() -> dict[str, str]:
            application = self._applications.get(application_id)
            if application is None:
                raise ApplicationNotFound(f"application {application_id} does not exist")
            try:
                status = ApplicationStatus(new_status)
            except ValueError as exc:
                raise InvalidApplication(
                    [
                        (
                            "status",
                            "status must be one of: draft, submitted, interview, rejected, offer",
                        )
                    ]
                ) from exc
            if status == ApplicationStatus.submitted:
                raise SubmitRequiresUserApproval(
                    [("status", "submitted can only be set by the user's approve action")]
                )
            now = self._clock.now()
            updated = application.change_status(status, now)
            self._applications.save(updated)
            _audit(
                self._audit,
                self._actor,
                now,
                updated.id,
                application.status.value,
                updated.status.value,
                UPDATE_APPLICATION,
            )
            return _as_record(_result(updated))

        stored = self._idempotency.get(idempotency_key.strip()) if isinstance(idempotency_key, str) else None
        result = replay_or_run(self._idempotency, idempotency_key, payload, run)
        return _from_record(result, replayed=stored is not None)


class ApproveSubmit:
    """The only use case that may set submitted. It records a UserApproval in the domain."""

    def __init__(
        self,
        applications: ApplicationRepository,
        idempotency: IdempotencyStore,
        clock: Clock,
        audit: AuditLog | None = None,
    ):
        self._applications = applications
        self._idempotency = idempotency
        self._clock = clock
        self._audit = audit

    def execute(self, application_id: str, idempotency_key: str) -> TrackerResult:
        payload = {"action": "approve_submit", "application_id": application_id}

        def run() -> dict[str, str]:
            application = self._applications.get(application_id)
            if application is None:
                raise ApplicationNotFound(f"application {application_id} does not exist")
            now = self._clock.now()
            approval = UserApproval(application_id=application.id, approved_at=now)
            updated = application.approve_submit(approval, now)
            self._applications.save(updated)
            _audit(
                self._audit,
                LOCAL_ACTOR,
                now,
                updated.id,
                application.status.value,
                updated.status.value,
            )
            return _as_record(_result(updated))

        stored = (
            self._idempotency.get(idempotency_key.strip())
            if isinstance(idempotency_key, str)
            else None
        )
        result = replay_or_run(self._idempotency, idempotency_key, payload, run)
        return _from_record(result, replayed=stored is not None)
