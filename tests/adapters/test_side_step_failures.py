"""Layer: test.
Role: A failed side step still gives a review screen; a failed extraction stops the run.
Depends on: the standard library, adapters, application, and FastAPI's test client.
"""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from jobwatch_intake.adapters.outbound.json_application_repository import JsonApplicationRepository
from jobwatch_intake.adapters.outbound.json_review_repository import JsonReviewRepository
from jobwatch_intake.application import prepare_review
from jobwatch_intake.application.llm import LlmCompletion, LlmError
from jobwatch_intake.domain.application import ApplicationStatus
from tests.review_setup import EXAMPLES, make_app, make_prepare, prepared, save_example_job


class _Llm:
    """Answers the two model steps from the example fixtures, or fails the one named."""

    def __init__(self, failing: str):
        self._failing = failing

    def complete(self, messages):
        step = "summary" if "you summarize" in messages[0].content.lower() else "extraction"
        if step == self._failing:
            raise LlmError(f"LLM request failed: <{step}> timed out")
        path = EXAMPLES / "llm" / f"{step}-junior-data-engineer.json"
        return LlmCompletion(text=path.read_text(encoding="utf-8"), model="scripted")


def _page(data_dir: Path, application_id: str) -> str:
    client = TestClient(make_app(data_dir), base_url="http://127.0.0.1")
    response = client.get(f"/applications/{application_id}")
    assert response.status_code == 200
    return response.text


def test_summary_failure_still_shows_the_review(tmp_path: Path):
    job_id = save_example_job(tmp_path)
    packet = make_prepare(tmp_path, _Llm("summary")).execute(job_id)
    assert packet.summary is None
    assert packet.fit.score is not None
    assert JsonReviewRepository(tmp_path / "reviews").get(packet.application_id) == packet
    page = _page(tmp_path, packet.application_id)
    assert "This review is incomplete" in page
    assert "Missing: the summary." in page
    assert "No summary was made: LLM request failed: &lt;summary&gt; timed out" in page
    assert "Dear hiring team," in page
    assert "Mark as submitted" in page


def test_cv_suggestion_failure_still_shows_the_review(tmp_path: Path, monkeypatch):
    def broken(self, profile, extraction):
        raise KeyError("section <x>")

    monkeypatch.setattr(prepare_review.SuggestCv, "execute", broken)
    job_id = save_example_job(tmp_path)
    packet = make_prepare(tmp_path).execute(job_id)
    assert packet.cv_suggestions == ()
    assert JsonReviewRepository(tmp_path / "reviews").get(packet.application_id) == packet
    page = _page(tmp_path, packet.application_id)
    assert "Missing: the CV suggestions." in page
    assert "CV suggestions could not be made" in page
    assert "section &lt;x&gt;" in page
    assert "No suggestions for this posting" not in page


def test_extraction_failure_stops_and_stores_nothing(tmp_path: Path):
    job_id = save_example_job(tmp_path)
    with pytest.raises(LlmError):
        make_prepare(tmp_path, _Llm("extraction")).execute(job_id)
    assert not (tmp_path / "reviews").exists()
    assert not (tmp_path / "applications").exists()
    assert not (tmp_path / "drafts").exists()


def test_screen_shows_breakdown_and_warnings(tmp_path: Path):
    application_id = prepared(tmp_path)
    path = tmp_path / "reviews" / f"{application_id}.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    saved["fit"]["warnings"] = ["Check <this> yourself."]
    path.write_text(json.dumps(saved), encoding="utf-8")
    page = _page(tmp_path, application_id)
    for part, maximum in (("Required skills", 50), ("Required languages", 25), ("Experience", 15), ("Location", 10)):
        assert f"<td>{part}</td><td>" in page
        assert f" / {maximum}</td>" in page
    assert "Warnings: check these yourself" in page
    assert "Check &lt;this&gt; yourself." in page
    assert "This review is incomplete" not in page


def test_no_page_may_be_framed(tmp_path: Path):
    application_id = prepared(tmp_path)
    client = TestClient(make_app(tmp_path), base_url="http://127.0.0.1")
    responses = (
        client.get("/"),
        client.get(f"/applications/{application_id}"),
        client.get("/applications/app-000000000000"),
        client.post(f"/applications/{application_id}/submit", data={"csrf_token": "wrong"}),
        client.get("/", headers={"host": "evil.example"}),
    )
    assert [response.status_code for response in responses] == [200, 200, 404, 403, 400]
    assert all(response.headers["x-frame-options"] == "DENY" for response in responses)


def test_a_damaged_profile_gives_a_message_and_cannot_submit(tmp_path: Path):
    application_id = prepared(tmp_path)
    client = TestClient(make_app(tmp_path), base_url="http://127.0.0.1")
    page = client.get(f"/applications/{application_id}").text
    token = page.split("name='csrf_token' value='")[1].split("'")[0]
    (tmp_path / "profile.json").write_text("{broken", encoding="utf-8")
    shown = client.get(f"/applications/{application_id}")
    assert shown.status_code == 409
    assert "profile file" in shown.text
    submitted = client.post(f"/applications/{application_id}/submit", data={"csrf_token": token})
    assert submitted.status_code == 409
    stored = JsonApplicationRepository(tmp_path / "applications").get(application_id)
    assert stored is not None
    assert stored.status == ApplicationStatus.draft
