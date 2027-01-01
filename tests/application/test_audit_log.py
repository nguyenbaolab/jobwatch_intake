"""Layer: test.
Role: Every tracker write leaves one audit row that names who, when, from, and to.
Depends on: application and adapters.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

from jobwatch_intake.adapters.outbound.json_profile_repository import JsonProfileRepository
from jobwatch_intake.adapters.outbound.json_application_repository import JsonApplicationRepository
from jobwatch_intake.adapters.outbound.json_audit_log import JsonAuditLog
from jobwatch_intake.adapters.outbound.json_draft_repository import JsonDraftRepository
from jobwatch_intake.adapters.outbound.json_idempotency_store import JsonIdempotencyStore
from jobwatch_intake.adapters.outbound.json_job_repository import JsonJobRepository
from jobwatch_intake.adapters.outbound.system_clock import SystemClock
from jobwatch_intake.application.audit import AuditEntry
from jobwatch_intake.application.save_letter import SaveTextDraft
from jobwatch_intake.application.tracker import ApproveSubmit, UpdateApplication
from tests.review_setup import prepared


def submitted(data_dir: Path) -> str:
    application_id = prepared(data_dir)
    ApproveSubmit(
        JsonApplicationRepository(data_dir / "applications"),
        JsonIdempotencyStore(data_dir / "idempotency.json"),
        SystemClock(),
        JsonAuditLog(data_dir / "audit.jsonl"),
    ).execute(application_id, "button")
    return application_id


def update_case(data_dir: Path) -> UpdateApplication:
    return UpdateApplication(
        JsonApplicationRepository(data_dir / "applications"),
        JsonIdempotencyStore(data_dir / "idempotency.json"),
        SystemClock(),
        JsonAuditLog(data_dir / "audit.jsonl"),
        actor="mcp-client",
    )


def rows(data_dir: Path):
    return JsonAuditLog(data_dir / "audit.jsonl").list_all()


def test_status_change_appends_who_when_from_to(tmp_path: Path):
    application_id = submitted(tmp_path)
    before = rows(tmp_path)
    result = update_case(tmp_path).execute(application_id, "interview", "k")
    added = rows(tmp_path)[len(before) :]
    assert len(added) == 1
    row = added[0]
    assert (row.actor, row.application_id) == ("mcp-client", application_id)
    assert (row.from_status, row.to_status) == ("submitted", "interview")
    assert row.at.isoformat() == result.updated_at
    assert row.action == "update_application"
    assert (before[-1].actor, before[-1].action) == ("local-user", "status_change")


def test_save_draft_appends_one_row_without_the_text(tmp_path: Path):
    application_id = prepared(tmp_path)
    job_id = JsonApplicationRepository(tmp_path / "applications").get(application_id).job_id
    before = rows(tmp_path)
    SaveTextDraft(
        JsonJobRepository(tmp_path / "jobs"),
        JsonApplicationRepository(tmp_path / "applications"),
        JsonDraftRepository(tmp_path / "drafts"),
        JsonIdempotencyStore(tmp_path / "idempotency.json"),
        SystemClock(),
        JsonAuditLog(tmp_path / "audit.jsonl"),
        JsonProfileRepository(tmp_path / "profile.json"),
        actor="mcp-client",
    ).execute(job_id, "A very private sentence.", "k")
    added = rows(tmp_path)[len(before) :]
    assert [(row.actor, row.action, row.from_status, row.to_status) for row in added] == [
        ("mcp-client", "save_draft", "draft", "draft")
    ]
    assert "private sentence" not in (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
    assert "private sentence" not in (tmp_path / "idempotency.json").read_text(encoding="utf-8")


def test_same_idempotency_key_does_not_append_again(tmp_path: Path):
    application_id = submitted(tmp_path)
    update = update_case(tmp_path)
    update.execute(application_id, "interview", "k")
    count = len(rows(tmp_path))
    assert update.execute(application_id, "interview", "k").replayed
    assert len(rows(tmp_path)) == count


def test_audit_rows_are_not_deleted(tmp_path: Path):
    application_id = submitted(tmp_path)
    log = tmp_path / "audit.jsonl"
    before = log.read_bytes()
    update = update_case(tmp_path)
    update.execute(application_id, "interview", "k1")
    update.execute(application_id, "offer", "k2")
    assert log.read_bytes().startswith(before)
    assert len(rows(tmp_path)) == len(before.splitlines()) + 2


def test_rows_written_before_action_still_load(tmp_path: Path):
    log = tmp_path / "audit.jsonl"
    old = {
        "actor": "local-user",
        "at": "2026-12-01T10:00:00+00:00",
        "application_id": "app-000000000000",
        "from_status": "draft",
        "to_status": "submitted",
    }
    log.write_text(json.dumps(old) + "\n", encoding="utf-8")
    JsonAuditLog(log).append(
        AuditEntry(
            actor="mcp-client",
            at=datetime(2026, 12, 2, tzinfo=timezone.utc),
            application_id="app-000000000000",
            from_status="submitted",
            to_status="interview",
            action="update_application",
        )
    )
    first, second = JsonAuditLog(log).list_all()
    assert (first.action, first.to_status) == ("status_change", "submitted")
    assert second.action == "update_application"
