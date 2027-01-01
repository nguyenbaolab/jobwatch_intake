"""Layer: test.
Role: Repeating a tracker write with the same key writes nothing twice, also for stored data.
Depends on: application and adapters.
"""

import hashlib
import json
from pathlib import Path

from jobwatch_intake.adapters.outbound.json_profile_repository import JsonProfileRepository
from jobwatch_intake.adapters.outbound.json_application_repository import JsonApplicationRepository
from jobwatch_intake.adapters.outbound.json_audit_log import JsonAuditLog
from jobwatch_intake.adapters.outbound.json_draft_repository import JsonDraftRepository
from jobwatch_intake.adapters.outbound.json_idempotency_store import JsonIdempotencyStore
from jobwatch_intake.adapters.outbound.json_job_repository import JsonJobRepository
from jobwatch_intake.adapters.outbound.system_clock import SystemClock
from jobwatch_intake.application.save_letter import SaveTextDraft
from jobwatch_intake.application.tracker import ApproveSubmit, UpdateApplication
from tests.review_setup import prepared


def job_of(data_dir: Path, application_id: str) -> str:
    return JsonApplicationRepository(data_dir / "applications").get(application_id).job_id


def test_same_key_returns_the_first_draft(tmp_path: Path):
    application_id = prepared(tmp_path)
    drafts = JsonDraftRepository(tmp_path / "drafts")
    save = SaveTextDraft(
        JsonJobRepository(tmp_path / "jobs"),
        JsonApplicationRepository(tmp_path / "applications"),
        drafts,
        JsonIdempotencyStore(tmp_path / "idempotency.json"),
        SystemClock(),
        JsonAuditLog(tmp_path / "audit.jsonl"),
        JsonProfileRepository(tmp_path / "profile.json"),
    )
    job_id = job_of(tmp_path, application_id)
    first = save.execute(job_id, "First.", "k")
    stored = drafts.get_text(first.draft_id)
    again = save.execute(job_id, "First.", "k")
    assert (again.draft_id, again.saved_at, again.replayed) == (
        first.draft_id,
        first.saved_at,
        True,
    )
    assert drafts.get_text(first.draft_id) == stored


def test_same_key_does_not_apply_status_twice(tmp_path: Path):
    application_id = prepared(tmp_path)
    applications = JsonApplicationRepository(tmp_path / "applications")
    store = JsonIdempotencyStore(tmp_path / "idempotency.json")
    ApproveSubmit(applications, store, SystemClock()).execute(application_id, "button")
    update = UpdateApplication(applications, store, SystemClock())
    first = update.execute(application_id, "interview", "k")
    stored = applications.get(application_id)
    again = update.execute(application_id, "interview", "k")
    assert again.replayed and again.updated_at == first.updated_at
    assert applications.get(application_id).updated_at == stored.updated_at


def test_record_stored_before_the_tools_still_replays(tmp_path: Path):
    """A week 2 submit record, written by hand in its stored shape."""
    application_id = prepared(tmp_path)
    payload = {"action": "approve_submit", "application_id": application_id}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    record = {
        f"submit-{application_id}": {
            "fingerprint": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
            "result": {
                "application_id": application_id,
                "job_id": job_of(tmp_path, application_id),
                "status": "submitted",
                "updated_at": "2026-12-01T10:00:00+00:00",
            },
        }
    }
    (tmp_path / "idempotency.json").write_text(json.dumps(record), encoding="utf-8")
    result = ApproveSubmit(
        JsonApplicationRepository(tmp_path / "applications"),
        JsonIdempotencyStore(tmp_path / "idempotency.json"),
        SystemClock(),
    ).execute(application_id, f"submit-{application_id}")
    assert (result.replayed, result.status) == (True, "submitted")
