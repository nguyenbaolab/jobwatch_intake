"""Layer: test.
Role: Review screen content, escaping, Host check, CSRF, and the submit button.
Depends on: adapters and FastAPI TestClient.
"""

from pathlib import Path

from fastapi.testclient import TestClient

from jobwatch_intake.adapters.outbound.json_application_repository import JsonApplicationRepository
from jobwatch_intake.adapters.outbound.json_job_repository import JsonJobRepository
from jobwatch_intake.adapters.outbound.json_review_repository import JsonReviewRepository
from jobwatch_intake.adapters.outbound.system_clock import SystemClock
from jobwatch_intake.application.save_job import SaveJob, SaveJobCommand
from jobwatch_intake.domain.application import ApplicationStatus
from tests.mcp_setup import ok
from tests.review_setup import make_app, make_prepare, prepared, save_example_job

BASE = "http://127.0.0.1"


def _client(data_dir: Path) -> TestClient:
    return TestClient(make_app(data_dir), base_url=BASE)


def _csrf(html: str) -> str:
    marker = "name='csrf_token' value='"
    start = html.index(marker) + len(marker)
    end = html.index("'", start)
    return html[start:end]


def test_screen_lists_job_summary_fit_and_letter(tmp_path: Path):
    application_id = prepared(tmp_path)
    client = _client(tmp_path)
    listing = client.get("/")
    assert listing.status_code == 200
    assert "Junior Data Engineer" in listing.text
    page = client.get(f"/applications/{application_id}")
    assert page.status_code == 200
    text = page.text
    assert "Junior Data Engineer" in text
    assert "Example Analytics Oy is hiring a junior data engineer" in text
    assert "Required skills" in text
    assert "python" in text
    assert "Fit score and reasons" in text
    assert "Skills: Python, SQL and Airflow." in text
    assert "cv-skills" in text
    assert "Python, SQL and Airflow" in text
    assert "CV sections copied into the letter" in text
    assert "Move a section up" in text
    assert "Skill not on your CV" in text
    assert "whole CV sections copied word for word" in text
    assert "No language model wrote any line of it" in text
    assert "Mark as submitted" in text
    assert "does not send the letter" in text


def test_submit_button_stays_off_until_the_review_screen_is_shown(tmp_path: Path):
    application_id = prepared(tmp_path)
    client = _client(tmp_path)
    denied = client.post(
        f"/applications/{application_id}/submit",
        data={"csrf_token": "nope", "idempotency_key": "k"},
    )
    assert denied.status_code in {403, 409}
    stored = JsonApplicationRepository(tmp_path / "applications").get(application_id)
    assert stored is not None
    assert stored.status == ApplicationStatus.draft
    page = client.get(f"/applications/{application_id}")
    token = _csrf(page.text)
    accepted = client.post(
        f"/applications/{application_id}/submit",
        data={"csrf_token": token, "idempotency_key": f"submit-{application_id}"},
        follow_redirects=True,
    )
    assert accepted.status_code == 200
    assert "submitted" in accepted.text
    stored = JsonApplicationRepository(tmp_path / "applications").get(application_id)
    assert stored is not None
    assert stored.status == ApplicationStatus.submitted


def test_get_cannot_mark_submitted(tmp_path: Path):
    application_id = prepared(tmp_path)
    client = _client(tmp_path)
    client.get(f"/applications/{application_id}")
    response = client.get(f"/applications/{application_id}/submit")
    assert response.status_code == 405
    stored = JsonApplicationRepository(tmp_path / "applications").get(application_id)
    assert stored is not None
    assert stored.status == ApplicationStatus.draft


def test_post_without_csrf_cannot_mark_submitted(tmp_path: Path):
    application_id = prepared(tmp_path)
    client = _client(tmp_path)
    client.get(f"/applications/{application_id}")
    response = client.post(
        f"/applications/{application_id}/submit",
        data={"idempotency_key": "k"},
    )
    assert response.status_code == 403
    stored = JsonApplicationRepository(tmp_path / "applications").get(application_id)
    assert stored is not None
    assert stored.status == ApplicationStatus.draft


def test_foreign_host_header_is_rejected(tmp_path: Path):
    application_id = prepared(tmp_path)
    client = _client(tmp_path)
    response = client.get(
        f"/applications/{application_id}",
        headers={"host": "evil.example"},
    )
    assert response.status_code == 400
    stored = JsonApplicationRepository(tmp_path / "applications").get(application_id)
    assert stored is not None
    assert stored.status == ApplicationStatus.draft


def test_non_ascii_csrf_and_bad_application_id_do_not_crash(tmp_path: Path):
    application_id = prepared(tmp_path)
    client = _client(tmp_path)
    page = client.get(f"/applications/{application_id}")
    token = _csrf(page.text)
    bad_csrf = client.post(
        f"/applications/{application_id}/submit",
        data={"csrf_token": "é", "idempotency_key": "k"},
    )
    assert bad_csrf.status_code == 403
    missing = client.get("/applications/..%5Cprofile")
    assert missing.status_code == 404
    stored = JsonApplicationRepository(tmp_path / "applications").get(application_id)
    assert stored is not None
    assert stored.status == ApplicationStatus.draft
    assert token


def test_job_and_letter_html_are_escaped(tmp_path: Path):
    job_id = save_example_job(tmp_path)
    jobs = JsonJobRepository(tmp_path / "jobs")
    job = jobs.get(job_id)
    assert job is not None
    poisoned = job.text + "\n<script>alert(1)</script>"
    SaveJob(jobs, SystemClock()).execute(
        SaveJobCommand(
            source=job.source,
            url=job.url,
            language=job.language.value,
            title=job.title,
            company=job.company,
            location=job.location,
            published_at=job.published_at,
            deadline=job.deadline,
            text=poisoned,
            force=True,
        )
    )
    packet = make_prepare(tmp_path).execute(job_id)
    page = _client(tmp_path).get(f"/applications/{packet.application_id}")
    assert "<script>alert(1)</script>" not in page.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page.text


def test_text_draft_is_shown_apart_and_escaped(tmp_path: Path):
    application_id = prepared(tmp_path)
    client = _client(tmp_path)
    heading = "Draft text saved through MCP"
    assert heading not in client.get(f"/applications/{application_id}").text
    job_id = JsonApplicationRepository(tmp_path / "applications").get(application_id).job_id
    ok(
        tmp_path,
        "jobwatch_save_draft",
        {"job_id": job_id, "draft_text": "<script>x()</script> Hi", "idempotency_key": "k"},
    )
    page = client.get(f"/applications/{application_id}").text
    assert f"{heading} — not checked against your CV" in page
    assert "<script>x()</script>" not in page
    assert "<pre>&lt;script&gt;x()&lt;/script&gt; Hi</pre>" in page
    # It sits apart from the letter and leaves the decision to the person as it was.
    letter = page.index("<h2>Draft letter</h2>")
    assert letter < page.index(heading) < page.index("<h2>CV sections copied into the letter</h2>")
    assert "Mark as submitted</button>" in page

    stored = next((tmp_path / "drafts").glob("*-text.json"))
    stored.write_text("{broken", encoding="utf-8")
    damaged = client.get(f"/applications/{application_id}")
    assert damaged.status_code == 200
    assert "cannot be read" in damaged.text


def test_hidden_characters_are_written_out_in_the_saved_draft(tmp_path: Path):
    application_id = prepared(tmp_path)
    ok(
        tmp_path,
        "jobwatch_save_draft",
        {
            "job_id": next((tmp_path / "jobs").glob("job-*.json")).stem,
            "draft_text": "Hello " + chr(0x202E) + "there.",
            "idempotency_key": "hidden-1",
        },
    )
    page = _client(tmp_path).get(f"/applications/{application_id}").text
    assert "Hello [U+202E]there." in page
    assert chr(0x202E) not in page


def test_a_review_that_cannot_be_built_does_not_count_as_shown(tmp_path: Path):
    application_id = prepared(tmp_path)
    profile = tmp_path / "profile.json"
    saved = profile.read_bytes()
    profile.write_text("not json", encoding="utf-8")
    client = _client(tmp_path)
    assert client.get(f"/applications/{application_id}").status_code == 409
    reviews = JsonReviewRepository(tmp_path / "reviews")
    assert not reviews.get(application_id).shown
    profile.write_bytes(saved)
    assert "Mark as submitted" in client.get(f"/applications/{application_id}").text
    assert reviews.get(application_id).shown


def test_a_second_view_does_not_rewrite_the_review(tmp_path: Path):
    application_id = prepared(tmp_path)
    client = _client(tmp_path)
    client.get(f"/applications/{application_id}")
    path = tmp_path / "reviews" / f"{application_id}.json"
    before = path.stat().st_mtime_ns
    client.get(f"/applications/{application_id}")
    assert path.stat().st_mtime_ns == before


def test_the_submit_button_does_not_take_a_key_from_the_client(tmp_path: Path):
    application_id = prepared(tmp_path)
    client = _client(tmp_path)
    token = _csrf(client.get(f"/applications/{application_id}").text)
    client.post(
        f"/applications/{application_id}/submit",
        data={"csrf_token": token, "idempotency_key": "mcp:chosen-by-client"},
    )
    stored = (tmp_path / "idempotency.json").read_text(encoding="utf-8")
    assert f"submit-{application_id}" in stored
    assert "chosen-by-client" not in stored


def test_an_oversized_form_is_refused(tmp_path: Path):
    application_id = prepared(tmp_path)
    client = _client(tmp_path)
    url = f"/applications/{application_id}/submit"
    assert client.post(url, data={"a": "x" * 100_001}).status_code == 413
    assert client.post(url, data={f"f{n}": "1" for n in range(21)}).status_code == 413
