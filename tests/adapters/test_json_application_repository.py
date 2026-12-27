"""Layer: test.
Role: Check application and draft JSON stores.
Depends on: the outbound adapters, application, and domain.
"""

from datetime import datetime, timezone
from pathlib import Path

from jobwatch_intake.adapters.outbound.json_application_repository import JsonApplicationRepository
from jobwatch_intake.adapters.outbound.json_draft_repository import JsonDraftRepository
from jobwatch_intake.adapters.outbound.json_idempotency_store import JsonIdempotencyStore
from jobwatch_intake.application.ports import IdempotencyRecord, LetterDraft
from jobwatch_intake.domain.application import Application
from jobwatch_intake.domain.letter import CoverLetter, LetterClaim

WHEN = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
JOB_ID = "job-a1abfcca01d0"


def test_application_round_trip_and_lookup_by_job(tmp_path: Path):
    repository = JsonApplicationRepository(tmp_path)
    application = Application.create(JOB_ID, WHEN)
    repository.save(application)
    loaded = repository.get(application.id)
    assert loaded is not None
    assert loaded.status == application.status
    assert loaded.job_id == JOB_ID
    by_job = repository.get_by_job(JOB_ID)
    assert by_job is not None
    assert by_job.id == application.id
    assert list(tmp_path.glob("*.tmp")) == []


def test_draft_round_trip_does_not_leave_a_temp_file(tmp_path: Path):
    letter = CoverLetter(
        job_id=JOB_ID,
        body="Hello. I have used Python, SQL and Airflow. Thank you.",
        claims=(
            LetterClaim(
                sentence="I have used Python, SQL and Airflow.",
                cv_section_id="cv-skills",
                quote="Python, SQL and Airflow",
            ),
        ),
    )
    draft = LetterDraft(
        id="draft-1",
        job_id=JOB_ID,
        application_id="app-aaaaaaaaaaaa",
        letter=letter,
        saved_at=WHEN,
    )
    repository = JsonDraftRepository(tmp_path)
    repository.save(draft)
    loaded = repository.get("draft-1")
    assert loaded is not None
    assert loaded.letter.body == letter.body
    assert loaded.status == "draft"
    assert list(tmp_path.glob("*.tmp")) == []


def test_idempotency_store_round_trip(tmp_path: Path):
    store = JsonIdempotencyStore(tmp_path / "idempotency.json")
    store.put(
        IdempotencyRecord(
            key="key-1",
            fingerprint="abc",
            result={"application_id": "app-aaaaaaaaaaaa", "status": "draft"},
        )
    )
    loaded = store.get("key-1")
    assert loaded is not None
    assert loaded.fingerprint == "abc"
    assert loaded.result["status"] == "draft"
