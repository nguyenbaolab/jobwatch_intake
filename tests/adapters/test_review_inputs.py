"""Layer: test.
Role: A posting or a CV that changed after the review was prepared cannot be marked submitted.
Depends on: the standard library, the entry point, adapters, and FastAPI's test client.
"""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from jobwatch_intake.__main__ import main
from jobwatch_intake.adapters.outbound.json_application_repository import JsonApplicationRepository
from jobwatch_intake.adapters.outbound.json_review_repository import JsonReviewRepository
from jobwatch_intake.application.review_packet import UnreadableReview
from jobwatch_intake.domain.application import ApplicationStatus
from tests.review_setup import EXAMPLES, make_app, prepared

SUBMIT_BUTTON = "<button type='submit'>Mark as submitted</button>"


def _client(data_dir: Path) -> TestClient:
    return TestClient(make_app(data_dir), base_url="http://127.0.0.1")


def _token(page: str) -> str:
    return page.split("name='csrf_token' value='")[1].split("'")[0]


def _submit(client: TestClient, application_id: str, token: str):
    return client.post(
        f"/applications/{application_id}/submit",
        data={"csrf_token": token, "idempotency_key": f"submit-{application_id}"},
        follow_redirects=False,
    )


def _status(data_dir: Path, application_id: str) -> ApplicationStatus:
    return JsonApplicationRepository(data_dir / "applications").get(application_id).status


def _edit_json(path: Path, change) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def _job_file(data_dir: Path) -> Path:
    return next((data_dir / "jobs").glob("job-*.json"))


def _letter(data_dir: Path, application_id: str) -> str:
    return JsonReviewRepository(data_dir / "reviews").get(application_id).letter.body


def _show_then_change_then_submit(data_dir: Path, path_of, change) -> None:
    """The person reads the review, something is edited, then they press the button."""
    application_id = prepared(data_dir)
    client = _client(data_dir)
    before = client.get(f"/applications/{application_id}").text
    assert SUBMIT_BUTTON in before
    assert "out of date" not in before
    _edit_json(path_of(data_dir), change)

    reply = _submit(client, application_id, _token(before))
    assert reply.status_code == 409, reply.text
    assert _status(data_dir, application_id) == ApplicationStatus.draft

    after = client.get(f"/applications/{application_id}").text
    assert "This review is out of date" in after
    assert SUBMIT_BUTTON not in after
    assert "Stop: do not use this draft" in after
    assert _submit(client, application_id, _token(after)).status_code == 409
    assert "(out of date)" in client.get("/").text
    assert _status(data_dir, application_id) == ApplicationStatus.draft


@pytest.mark.parametrize(
    "change",
    (
        lambda job: job.update(text=job["text"] + " Fluent Finnish is mandatory. Unpaid role."),
        lambda job: job.update(location="Rovaniemi"),
        lambda job: job.update(deadline="2026-12-31"),
        lambda job: job.update(url="https://example.invalid/jobs/other"),
        lambda job: job.update(published_at="2026-01-01"),
        lambda job: job.update(language="fi"),
    ),
    ids=("text", "location", "deadline", "url", "published_at", "language"),
)
def test_a_changed_posting_cannot_be_submitted(tmp_path: Path, change):
    _show_then_change_then_submit(tmp_path, _job_file, change)


def _drop_education(profile) -> None:
    profile["sections"] = [item for item in profile["sections"] if item["id"] != "cv-education-1"]


@pytest.mark.parametrize(
    "change",
    (
        lambda profile: profile.update(languages=[{"name": "swedish", "level": "basic"}]),
        lambda profile: profile.update(years_experience=0),
        lambda profile: profile.update(location="Oulu"),
        _drop_education,
    ),
    ids=("languages", "years_experience", "location", "section_not_in_the_letter"),
)
def test_a_changed_cv_cannot_be_submitted_even_when_the_letter_is_the_same(tmp_path: Path, change):
    _show_then_change_then_submit(tmp_path, lambda data_dir: data_dir / "profile.json", change)


def test_the_screen_says_what_changed(tmp_path: Path):
    application_id = prepared(tmp_path)
    client = _client(tmp_path)
    _edit_json(tmp_path / "profile.json", lambda profile: profile.update(years_experience=9))
    page = client.get(f"/applications/{application_id}").text
    assert "your CV or profile changed" in page
    assert "the posting changed" not in page
    _edit_json(_job_file(tmp_path), lambda job: job.update(location="Oulu"))
    page = client.get(f"/applications/{application_id}").text
    assert "the posting and your CV or profile changed" in page
    assert "This is the posting as saved now, not the one that was scored." in page


@pytest.mark.parametrize("captured_at_only", (False, True))
def test_an_unchanged_review_can_be_submitted(tmp_path: Path, captured_at_only: bool):
    application_id = prepared(tmp_path)
    client = _client(tmp_path)
    page = client.get(f"/applications/{application_id}").text
    if captured_at_only:
        _edit_json(_job_file(tmp_path), lambda job: job.update(captured_at="2027-01-01T00:00:00+00:00"))
    assert _submit(client, application_id, _token(page)).status_code == 303
    assert _status(tmp_path, application_id) == ApplicationStatus.submitted


def test_saving_the_posting_again_with_force_and_new_text_blocks_submit(tmp_path: Path, capsys):
    application_id = prepared(tmp_path)
    client = _client(tmp_path)
    page = client.get(f"/applications/{application_id}").text
    job_file = _job_file(tmp_path)
    draft = tmp_path / "changed.txt"
    original = (EXAMPLES / "junior-data-engineer-helsinki.txt").read_text(encoding="utf-8")
    draft.write_text(original + "\nNight shifts are part of the job.\n", encoding="utf-8")
    assert main([str(draft), "--out", str(tmp_path / "jobs"), "--force"]) == 0
    assert _job_file(tmp_path) == job_file, "the job_id must not change"
    assert _submit(client, application_id, _token(page)).status_code == 409
    assert _status(tmp_path, application_id) == ApplicationStatus.draft


def test_a_packet_without_fingerprints_is_reported_and_the_index_still_works(tmp_path: Path):
    application_id = prepared(tmp_path)

    def older(packet) -> None:
        packet["format"] = 4
        packet.pop("job_fingerprint", None)
        packet.pop("profile_fingerprint", None)

    _edit_json(tmp_path / "reviews" / f"{application_id}.json", older)
    with pytest.raises(UnreadableReview):
        JsonReviewRepository(tmp_path / "reviews").get(application_id)
    client = _client(tmp_path)
    index = client.get("/")
    assert index.status_code == 200
    assert "Prepare it again" in index.text
    assert client.get(f"/applications/{application_id}").status_code == 409
