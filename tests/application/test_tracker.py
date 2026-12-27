"""Layer: test.
Role: Check application tracking, submit approval, and idempotency.
Depends on: application and domain.
"""

from datetime import date, datetime, timezone

import pytest

from jobwatch_intake.application.idempotency import IdempotencyConflict, MissingIdempotencyKey
from jobwatch_intake.application.ports import IdempotencyRecord
from jobwatch_intake.application.tracker import (
    ApproveSubmit,
    JobNotFound,
    OpenApplication,
    UpdateApplication,
)
from jobwatch_intake.domain.application import (
    Application,
    ApplicationStatus,
    SubmitRequiresUserApproval,
    make_application_id,
)
from jobwatch_intake.domain.job_posting import JobPosting, Language

WHEN = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
LATER = datetime(2026, 12, 2, 10, 0, 0, tzinfo=timezone.utc)
JOB_ID = "job-a1abfcca01d0"
BODY = "x" * 150


class FakeJobRepository:
    def __init__(self) -> None:
        self.jobs: dict[str, JobPosting] = {}

    def exists(self, job_id: str) -> bool:
        return job_id in self.jobs

    def locate(self, job_id: str) -> str:
        return f"memory:{job_id}"

    def save(self, job: JobPosting) -> str:
        self.jobs[job.id] = job
        return self.locate(job.id)

    def get(self, job_id: str) -> JobPosting | None:
        return self.jobs.get(job_id)


class FakeApplicationRepository:
    def __init__(self) -> None:
        self.items: dict[str, Application] = {}

    def get(self, application_id: str) -> Application | None:
        return self.items.get(application_id)

    def get_by_job(self, job_id: str) -> Application | None:
        for item in self.items.values():
            if item.job_id == job_id:
                return item
        return None

    def save(self, application: Application) -> str:
        self.items[application.id] = application
        return f"memory:{application.id}"

    def list_all(self) -> tuple[Application, ...]:
        return tuple(self.items.values())


class FakeIdempotencyStore:
    def __init__(self) -> None:
        self.records: dict[str, IdempotencyRecord] = {}

    def get(self, key: str) -> IdempotencyRecord | None:
        return self.records.get(key)

    def put(self, record: IdempotencyRecord) -> None:
        self.records[record.key] = record


class FixedClock:
    def __init__(self, moment: datetime) -> None:
        self._moment = moment

    def now(self) -> datetime:
        return self._moment


def _job() -> JobPosting:
    return JobPosting(
        id=JOB_ID,
        source="example-board",
        url="https://example.invalid/jobs/1",
        language=Language.en,
        title="Junior Data Engineer",
        company="Example Analytics Oy",
        location="Helsinki",
        published_at=date(2026, 11, 18),
        deadline=date(2026, 12, 15),
        text=BODY,
        captured_at=WHEN,
    )


def _open(jobs: FakeJobRepository, applications: FakeApplicationRepository) -> None:
    jobs.save(_job())
    OpenApplication(applications, jobs, FixedClock(WHEN)).execute(JOB_ID)


def test_open_application_creates_a_draft_for_a_saved_job():
    jobs = FakeJobRepository()
    applications = FakeApplicationRepository()
    jobs.save(_job())
    result = OpenApplication(applications, jobs, FixedClock(WHEN)).execute(JOB_ID)
    assert result.status == "draft"
    assert result.application_id == make_application_id(JOB_ID)


def test_open_application_requires_a_saved_job():
    with pytest.raises(JobNotFound):
        OpenApplication(FakeApplicationRepository(), FakeJobRepository(), FixedClock(WHEN)).execute(
            JOB_ID
        )


def test_update_application_cannot_set_submitted():
    jobs = FakeJobRepository()
    applications = FakeApplicationRepository()
    _open(jobs, applications)
    update = UpdateApplication(applications, FakeIdempotencyStore(), FixedClock(LATER))
    with pytest.raises(SubmitRequiresUserApproval):
        update.execute(make_application_id(JOB_ID), "submitted", "key-1")
    stored = applications.get(make_application_id(JOB_ID))
    assert stored is not None
    assert stored.status == ApplicationStatus.draft


def test_approve_submit_sets_submitted():
    jobs = FakeJobRepository()
    applications = FakeApplicationRepository()
    _open(jobs, applications)
    result = ApproveSubmit(applications, FakeIdempotencyStore(), FixedClock(LATER)).execute(
        make_application_id(JOB_ID), "key-submit"
    )
    assert result.status == "submitted"


def test_same_key_and_same_content_returns_the_first_result():
    jobs = FakeJobRepository()
    applications = FakeApplicationRepository()
    store = FakeIdempotencyStore()
    _open(jobs, applications)
    submitted = ApproveSubmit(applications, store, FixedClock(LATER)).execute(
        make_application_id(JOB_ID), "key-submit"
    )
    UpdateApplication(applications, store, FixedClock(LATER)).execute(
        make_application_id(JOB_ID), "interview", "key-interview"
    )
    replay = ApproveSubmit(applications, store, FixedClock(LATER)).execute(
        make_application_id(JOB_ID), "key-submit"
    )
    assert replay.replayed is True
    assert replay.status == submitted.status == "submitted"
    current = applications.get(make_application_id(JOB_ID))
    assert current is not None
    assert current.status == ApplicationStatus.interview


def test_same_key_and_different_content_is_an_error():
    jobs = FakeJobRepository()
    applications = FakeApplicationRepository()
    store = FakeIdempotencyStore()
    _open(jobs, applications)
    ApproveSubmit(applications, store, FixedClock(LATER)).execute(
        make_application_id(JOB_ID), "shared-key"
    )
    with pytest.raises(IdempotencyConflict):
        UpdateApplication(applications, store, FixedClock(LATER)).execute(
            make_application_id(JOB_ID), "interview", "shared-key"
        )


def test_tracker_write_requires_an_idempotency_key():
    jobs = FakeJobRepository()
    applications = FakeApplicationRepository()
    _open(jobs, applications)
    with pytest.raises(MissingIdempotencyKey):
        ApproveSubmit(applications, FakeIdempotencyStore(), FixedClock(LATER)).execute(
            make_application_id(JOB_ID), "  "
        )
