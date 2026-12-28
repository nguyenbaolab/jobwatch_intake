"""Layer: test.
Role: Submit is refused when the CV changed, and old review packets are reported, not crashed on.
Depends on: application and adapters.
"""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from jobwatch_intake.adapters.outbound.json_application_repository import JsonApplicationRepository
from jobwatch_intake.adapters.outbound.json_idempotency_store import JsonIdempotencyStore
from jobwatch_intake.adapters.outbound.json_job_repository import JsonJobRepository
from jobwatch_intake.adapters.outbound.json_profile_repository import JsonProfileRepository
from jobwatch_intake.adapters.outbound.json_review_repository import JsonReviewRepository
from jobwatch_intake.adapters.outbound.system_clock import SystemClock
from jobwatch_intake.application.review import ApproveFromReview, MarkReviewShown
from jobwatch_intake.application.review_packet import UnreadableReview
from jobwatch_intake.domain.application import ApplicationStatus, InvalidApplication
from jobwatch_intake.domain.letter import InvalidLetter
from tests.review_setup import make_app, make_prepare, prepared


def _approve(data_dir: Path) -> ApproveFromReview:
    return ApproveFromReview(
        JsonReviewRepository(data_dir / "reviews"),
        JsonApplicationRepository(data_dir / "applications"),
        JsonIdempotencyStore(data_dir / "idempotency.json"),
        SystemClock(),
        jobs=JsonJobRepository(data_dir / "jobs"),
        profiles=JsonProfileRepository(data_dir / "profile.json"),
    )


def _status(data_dir: Path, application_id: str) -> ApplicationStatus:
    return JsonApplicationRepository(data_dir / "applications").get(application_id).status


def _show(data_dir: Path, application_id: str) -> None:
    MarkReviewShown(JsonReviewRepository(data_dir / "reviews"), SystemClock()).execute(application_id)


def _replace_in_profile(data_dir: Path, old: str, new: str) -> None:
    path = data_dir / "profile.json"
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


@pytest.mark.parametrize(
    ("old", "new"),
    (
        ("built retail data pipelines", "never built retail data pipelines"),
        ('"skills": ["python", "sql", "airflow"]', '"skills": ["python", "sql"]'),
    ),
)
def test_approve_refuses_when_cv_changed(tmp_path: Path, old: str, new: str):
    application_id = prepared(tmp_path)
    _show(tmp_path, application_id)
    _replace_in_profile(tmp_path, old, new)
    with pytest.raises(InvalidLetter, match="no longer matches"):
        _approve(tmp_path).execute(application_id, "key-submit")
    assert _status(tmp_path, application_id) == ApplicationStatus.draft


def test_preparing_again_after_a_cv_change_allows_approval(tmp_path: Path):
    application_id = prepared(tmp_path)
    _replace_in_profile(tmp_path, "built retail data pipelines", "maintained retail data pipelines")
    job_id = JsonReviewRepository(tmp_path / "reviews").get(application_id).job_id
    make_prepare(tmp_path).execute(job_id)
    _show(tmp_path, application_id)
    assert _approve(tmp_path).execute(application_id, "key-submit").status == "submitted"


def _write_old_packet(data_dir: Path, application_id: str) -> None:
    """The shape written before the letter was assembled by code."""
    path = data_dir / "reviews" / f"{application_id}.json"
    packet = json.loads(path.read_text(encoding="utf-8"))
    del packet["format"]
    del packet["cv_suggestions"]
    packet["cv_edits"] = []
    del packet["letter"]["section_ids"]
    packet["letter"]["claims"] = [
        {"sentence": "Python.", "cv_section_id": "cv-skills", "quote": "Python"}
    ]
    path.write_text(json.dumps(packet), encoding="utf-8")


@pytest.mark.parametrize("damage", ("old", "not json"))
def test_old_review_packet_does_not_break_the_index(tmp_path: Path, damage: str):
    application_id = prepared(tmp_path)
    if damage == "old":
        _write_old_packet(tmp_path, application_id)
    else:
        (tmp_path / "reviews" / f"{application_id}.json").write_text("{", encoding="utf-8")
    client = TestClient(make_app(tmp_path), base_url="http://127.0.0.1")
    index = client.get("/")
    assert index.status_code == 200
    assert application_id in index.text
    assert "Prepare it again" in index.text
    page = client.get(f"/applications/{application_id}")
    assert page.status_code == 409
    assert "prepare the review again" in page.text
    with pytest.raises(UnreadableReview):
        _approve(tmp_path).execute(application_id, "key-submit")
    assert _status(tmp_path, application_id) == ApplicationStatus.draft


def test_prepare_replaces_an_old_draft_packet(tmp_path: Path):
    application_id = prepared(tmp_path)
    reviews = JsonReviewRepository(tmp_path / "reviews")
    job_id = reviews.get(application_id).job_id
    _write_old_packet(tmp_path, application_id)
    make_prepare(tmp_path).execute(job_id)
    assert reviews.get(application_id) is not None
    assert reviews.list_unreadable() == ()


def test_prepare_leaves_a_submitted_application_with_an_old_packet_alone(tmp_path: Path):
    application_id = prepared(tmp_path)
    job_id = JsonReviewRepository(tmp_path / "reviews").get(application_id).job_id
    _show(tmp_path, application_id)
    _approve(tmp_path).execute(application_id, "key-submit")
    _write_old_packet(tmp_path, application_id)
    before = (tmp_path / "reviews" / f"{application_id}.json").read_text(encoding="utf-8")
    with pytest.raises(InvalidApplication, match="left unchanged"):
        make_prepare(tmp_path).execute(job_id)
    assert (tmp_path / "reviews" / f"{application_id}.json").read_text(encoding="utf-8") == before
    assert _status(tmp_path, application_id) == ApplicationStatus.submitted
