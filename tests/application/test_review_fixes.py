"""Layer: test.
Role: Reproduce the review must-fix and selected should-fix cases.
Depends on: application, adapters, and domain.
"""

import json
from pathlib import Path

import pytest

from jobwatch_intake.adapters.outbound.json_application_repository import JsonApplicationRepository
from jobwatch_intake.adapters.outbound.json_audit_log import JsonAuditLog
from jobwatch_intake.adapters.outbound.json_draft_repository import JsonDraftRepository
from jobwatch_intake.adapters.outbound.json_idempotency_store import JsonIdempotencyStore
from jobwatch_intake.adapters.outbound.json_job_repository import JsonJobRepository
from jobwatch_intake.adapters.outbound.json_profile_repository import JsonProfileRepository
from jobwatch_intake.adapters.outbound.json_review_repository import JsonReviewRepository
from jobwatch_intake.adapters.outbound.llm_summarizer import InvalidSummaryOutput, parse_summary
from jobwatch_intake.adapters.outbound.system_clock import SystemClock
from jobwatch_intake.application.prepare_review import PrepareReview
from jobwatch_intake.application.review import (
    ApproveFromReview,
    DisregardReview,
    MarkReviewShown,
    ReviewRefused,
)
from jobwatch_intake.application.tracker import ApproveSubmit, OpenApplication, UpdateApplication
from jobwatch_intake.domain.application import ApplicationStatus, InvalidApplication
from jobwatch_intake.domain.letter import InvalidLetter
from tests.review_setup import make_prepare, prepared, save_example_job


def test_summary_keeps_nodejs_and_counts_list_items():
    three = ["The company is hiring.", "The role uses Node.js daily.", "The work is hybrid."]
    kept = parse_summary(json.dumps({"sentences": three}))
    assert "Node.js" in kept
    assert "Node. js" not in kept
    with pytest.raises(InvalidSummaryOutput, match="got 2"):
        parse_summary(json.dumps({"sentences": ["Node.js role.", "Apply soon."]}))


def test_prepare_does_not_overwrite_a_submitted_draft(tmp_path: Path):
    application_id = prepared(tmp_path)
    reviews = JsonReviewRepository(tmp_path / "reviews")
    MarkReviewShown(reviews, SystemClock()).execute(application_id)
    ApproveFromReview(
        reviews,
        JsonApplicationRepository(tmp_path / "applications"),
        JsonIdempotencyStore(tmp_path / "idempotency.json"),
        SystemClock(),
        jobs=JsonJobRepository(tmp_path / "jobs"),
        profiles=JsonProfileRepository(tmp_path / "profile.json"),
        audit=JsonAuditLog(tmp_path / "audit.jsonl"),
    ).execute(application_id, "key-submit")
    draft_before = JsonDraftRepository(tmp_path / "drafts").get("draft-" + application_id[4:])
    packet_before = reviews.get(application_id)
    assert draft_before is not None and packet_before is not None
    reused = make_prepare(tmp_path).execute(packet_before.job_id)
    draft_after = JsonDraftRepository(tmp_path / "drafts").get(draft_before.id)
    packet_after = reviews.get(application_id)
    stored = JsonApplicationRepository(tmp_path / "applications").get(application_id)
    assert reused.application_id == application_id
    assert draft_after is not None and packet_after is not None and stored is not None
    assert stored.status == ApplicationStatus.submitted
    assert draft_after.saved_at == draft_before.saved_at
    assert packet_after.prepared_at == packet_before.prepared_at
    assert packet_after.letter.body == packet_before.letter.body


def test_approve_rebuilds_the_letter_before_submitting(tmp_path: Path):
    application_id = prepared(tmp_path)
    profile_path = tmp_path / "profile.json"
    payload = profile_path.read_text(encoding="utf-8")
    profile_path.write_text(payload.replace("cv-skills", "cv-skills-removed"), encoding="utf-8")
    reviews = JsonReviewRepository(tmp_path / "reviews")
    MarkReviewShown(reviews, SystemClock()).execute(application_id)
    approve = ApproveFromReview(
        reviews,
        JsonApplicationRepository(tmp_path / "applications"),
        JsonIdempotencyStore(tmp_path / "idempotency.json"),
        SystemClock(),
        jobs=JsonJobRepository(tmp_path / "jobs"),
        profiles=JsonProfileRepository(tmp_path / "profile.json"),
    )
    with pytest.raises(InvalidLetter):
        approve.execute(application_id, "key-submit")
    stored = JsonApplicationRepository(tmp_path / "applications").get(application_id)
    assert stored is not None
    assert stored.status == ApplicationStatus.draft


def test_disregard_is_refused_after_submitted(tmp_path: Path):
    application_id = prepared(tmp_path)
    reviews = JsonReviewRepository(tmp_path / "reviews")
    applications = JsonApplicationRepository(tmp_path / "applications")
    MarkReviewShown(reviews, SystemClock()).execute(application_id)
    ApproveFromReview(
        reviews,
        applications,
        JsonIdempotencyStore(tmp_path / "idempotency.json"),
        SystemClock(),
        jobs=JsonJobRepository(tmp_path / "jobs"),
        profiles=JsonProfileRepository(tmp_path / "profile.json"),
    ).execute(application_id, "key-submit")
    with pytest.raises(ReviewRefused):
        DisregardReview(reviews, SystemClock(), applications).execute(application_id)
    packet = reviews.get(application_id)
    assert packet is not None
    assert packet.disregarded_at is None


def test_audit_log_appends_status_changes_without_cv_or_letter(tmp_path: Path):
    job_id = save_example_job(tmp_path)
    make_prepare(tmp_path).execute(job_id)
    application_id = JsonApplicationRepository(tmp_path / "applications").list_all()[0].id
    reviews = JsonReviewRepository(tmp_path / "reviews")
    MarkReviewShown(reviews, SystemClock()).execute(application_id)
    ApproveSubmit(
        JsonApplicationRepository(tmp_path / "applications"),
        JsonIdempotencyStore(tmp_path / "idempotency.json"),
        SystemClock(),
        JsonAuditLog(tmp_path / "audit.jsonl"),
    ).execute(application_id, "key-submit")
    UpdateApplication(
        JsonApplicationRepository(tmp_path / "applications"),
        JsonIdempotencyStore(tmp_path / "idempotency.json"),
        SystemClock(),
        JsonAuditLog(tmp_path / "audit.jsonl"),
    ).execute(application_id, "interview", "key-interview")
    ApproveSubmit(
        JsonApplicationRepository(tmp_path / "applications"),
        JsonIdempotencyStore(tmp_path / "idempotency.json"),
        SystemClock(),
        JsonAuditLog(tmp_path / "audit.jsonl"),
    ).execute(application_id, "key-submit")
    rows = JsonAuditLog(tmp_path / "audit.jsonl").list_all()
    assert [row.to_status for row in rows] == ["draft", "submitted", "interview"]
    raw = (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
    assert "Python" not in raw
    assert "Dear hiring team" not in raw
    first = raw.splitlines()[0]
    JsonAuditLog(tmp_path / "audit.jsonl").append(rows[0])
    assert (tmp_path / "audit.jsonl").read_text(encoding="utf-8").splitlines()[0] == first
