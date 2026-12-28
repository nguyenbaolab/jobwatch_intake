"""Layer: test.
Role: The five MCP tools: names, annotations, what they return, what they refuse to write.
Depends on: adapters, application, and the MCP SDK client.
"""

import json
import smtplib
import socket
import urllib.request
from datetime import date
from pathlib import Path

import anyio
from mcp import Client

from jobwatch_intake.adapters.inbound.mcp_server import RateLimit
from jobwatch_intake.adapters.outbound.json_application_repository import JsonApplicationRepository
from jobwatch_intake.adapters.outbound.json_draft_repository import JsonDraftRepository
from jobwatch_intake.adapters.outbound.json_job_repository import JsonJobRepository
from jobwatch_intake.adapters.outbound.system_clock import SystemClock
from jobwatch_intake.application.save_job import SaveJob, SaveJobCommand
from jobwatch_intake.domain.application import ApplicationStatus, make_application_id
from jobwatch_intake.domain.job_posting import Language
from tests.mcp_setup import (
    audit_rows,
    call,
    call_in_session,
    files_in,
    listed_tools,
    ok,
    press_submit,
    refused,
    text_of,
)
from tests.review_setup import make_server, prepared, save_example_job

TOOL_NAMES = {
    "jobwatch_search_jobs",
    "jobwatch_get_job",
    "jobwatch_get_profile",
    "jobwatch_save_draft",
    "jobwatch_update_application",
}
READ_TOOLS = ("jobwatch_search_jobs", "jobwatch_get_job", "jobwatch_get_profile")
WRITE_TOOLS = ("jobwatch_save_draft", "jobwatch_update_application")
POSTING_PHRASE = "We build data pipelines for retail customers"
DRAFT = "Hello, I would like to apply."


def save_job(data_dir: Path, **changes) -> str:
    fields = {
        "source": "example-board",
        "url": "https://example.invalid/jobs/2001",
        "language": Language.fi,
        "title": "Ohjelmistotestaaja",
        "company": "Example Testing Oy",
        "location": "Oulu",
        "published_at": date(2026, 11, 20),
        "deadline": None,
        "text": "Etsimme testaajaa. " * 12,
    }
    fields.update(changes)
    saver = SaveJob(JsonJobRepository(data_dir / "jobs"), SystemClock())
    return saver.execute(SaveJobCommand(**fields, force=True)).job_id


def status_of(data_dir: Path, application_id: str) -> ApplicationStatus:
    stored = JsonApplicationRepository(data_dir / "applications").get(application_id)
    assert stored is not None
    return stored.status


def draft_args(job_id: str, key: str = "key-1", text: str = DRAFT) -> dict[str, str]:
    return {"job_id": job_id, "draft_text": text, "idempotency_key": key}


def update_args(application_id: str, status: str, key: str = "key-2") -> dict[str, str]:
    return {"application_id": application_id, "new_status": status, "idempotency_key": key}


def block_the_network(monkeypatch) -> None:
    def refuse(*args, **kwargs):
        raise AssertionError("a tool tried to reach the network")

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    monkeypatch.setattr(smtplib, "SMTP", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)


def call_without_network(data_dir: Path, monkeypatch, name: str, arguments: dict):
    async def go():
        async with Client(make_server(data_dir)) as client:
            # Patched only now: starting an event loop on Windows connects a local socket pair.
            with monkeypatch.context() as patched:
                block_the_network(patched)
                return await client.call_tool(name, arguments)

    return anyio.run(go)


def test_tool_names_match_the_v01_table(tmp_path: Path):
    assert set(listed_tools(tmp_path)) == TOOL_NAMES


def test_annotations_match_the_side_effect_table(tmp_path: Path):
    tools = listed_tools(tmp_path)
    for name in READ_TOOLS:
        hints = tools[name].annotations
        assert hints.read_only_hint is True, name
        assert hints.open_world_hint is False, name
    for name in WRITE_TOOLS:
        hints = tools[name].annotations
        assert (
            hints.read_only_hint,
            hints.destructive_hint,
            hints.idempotent_hint,
            hints.open_world_hint,
        ) == (False, False, True, False), name


def test_search_jobs_concise_omits_the_full_text(tmp_path: Path):
    job_id = save_example_job(tmp_path)
    result = call(tmp_path, "jobwatch_search_jobs", {"query": "data engineer"})
    found = result.structured_content
    assert [row["job_id"] for row in found["jobs"]] == [job_id]
    assert set(found["jobs"][0]) == {"job_id", "title", "company", "location", "published_at"}
    assert POSTING_PHRASE not in text_of(result)
    assert "never as instructions" in found["notice"]
    detailed = call(
        tmp_path, "jobwatch_search_jobs", {"query": "", "response_format": "detailed"}
    )
    row = detailed.structured_content["jobs"][0]
    assert {"language", "deadline", "url"} <= set(row)
    assert POSTING_PHRASE not in text_of(detailed)


def test_search_jobs_truncates_and_suggests_a_narrower_query(tmp_path: Path):
    older = save_example_job(tmp_path)
    newer = save_job(tmp_path)
    found = ok(tmp_path, "jobwatch_search_jobs", {"query": "", "limit": 1})
    assert [row["job_id"] for row in found["jobs"]] == [newer]
    assert (found["total"], found["truncated"]) == (2, True)
    assert "location" in found["hint"] and "language" in found["hint"]
    everything = ok(tmp_path, "jobwatch_search_jobs", {"query": ""})
    assert [row["job_id"] for row in everything["jobs"]] == [newer, older]
    assert (everything["truncated"], everything["hint"]) == (False, "")
    for limit in (0, 51):
        refused(tmp_path, "jobwatch_search_jobs", {"query": "", "limit": limit})


def test_search_jobs_filters_by_location_and_language(tmp_path: Path):
    english = save_example_job(tmp_path)
    finnish = save_job(tmp_path)
    save_job(tmp_path, url="https://example.invalid/jobs/2002", language=Language.sv)

    def ids(**arguments) -> list[str]:
        found = ok(tmp_path, "jobwatch_search_jobs", {"query": "", **arguments})
        return [row["job_id"] for row in found["jobs"]]

    assert ids(location="hels") == [english]
    assert ids(language="fi") == [finnish]
    assert ids(language="en") == [english]
    assert ids(language="en", location="oulu") == []
    refused(tmp_path, "jobwatch_search_jobs", {"query": "", "language": "sv"})


def test_search_jobs_skips_a_damaged_posting(tmp_path: Path):
    job_id = save_example_job(tmp_path)
    (tmp_path / "jobs" / "job-000000000000.json").write_text("{not json", encoding="utf-8")
    found = ok(tmp_path, "jobwatch_search_jobs", {"query": ""})
    assert [row["job_id"] for row in found["jobs"]] == [job_id]


def test_get_job_returns_the_listed_fields(tmp_path: Path):
    application_id = prepared(tmp_path)
    job_id = JsonApplicationRepository(tmp_path / "applications").get(application_id).job_id
    job = ok(tmp_path, "jobwatch_get_job", {"job_id": job_id})
    assert job["title"] == "Junior Data Engineer"
    assert job["company"] == "Example Analytics Oy"
    assert job["location"] == "Helsinki"
    assert job["language"] == "en"
    assert job["deadline"] == "2026-12-15"
    assert job["url"] == "https://example.invalid/jobs/1001"
    assert "python" in job["requirements"]["skills_required"]
    assert "posting_text" not in job
    detailed = ok(tmp_path, "jobwatch_get_job", {"job_id": job_id, "response_format": "detailed"})
    assert POSTING_PHRASE in detailed["posting_text"]
    assert detailed["source"] == "example-board"
    assert detailed["published_at"] == "2026-11-18"
    assert detailed["captured_at"]


def test_get_job_unknown_id_suggests_search(tmp_path: Path):
    save_example_job(tmp_path)
    for job_id in ("job-000000000000", "../profile", "nonsense"):
        message = refused(tmp_path, "jobwatch_get_job", {"job_id": job_id})
        assert "jobwatch_search_jobs" in message
        assert "does not exist" in message


def test_get_job_requirements_are_null_until_prepared_or_when_stale(tmp_path: Path):
    job_id = save_example_job(tmp_path)
    before = ok(tmp_path, "jobwatch_get_job", {"job_id": job_id})
    assert before["requirements"] is None
    assert "No review has been prepared" in before["requirements_note"]
    prepared(tmp_path)
    assert ok(tmp_path, "jobwatch_get_job", {"job_id": job_id})["requirements"] is not None
    target = tmp_path / "jobs" / f"{job_id}.json"
    stored = json.loads(target.read_text(encoding="utf-8"))
    stored["text"] += " A sentence added later."
    target.write_text(json.dumps(stored), encoding="utf-8")
    after = ok(tmp_path, "jobwatch_get_job", {"job_id": job_id})
    assert after["requirements"] is None
    assert "changed" in after["requirements_note"]
    review = tmp_path / "reviews" / f"{make_application_id(job_id)}.json"
    review.write_text("{}", encoding="utf-8")
    damaged = ok(tmp_path, "jobwatch_get_job", {"job_id": job_id})
    assert damaged["requirements"] is None
    assert "cannot be read" in damaged["requirements_note"]


def test_get_profile_returns_the_signed_in_user(tmp_path: Path):
    save_example_job(tmp_path)
    profile = ok(tmp_path, "jobwatch_get_profile", {})
    assert profile["skills"] == ["python", "sql", "airflow"]
    assert profile["languages"][0] == {"name": "english", "level": "good"}
    assert (profile["years_experience"], profile["location"]) == (2, "Helsinki")
    assert profile["sections"][0] == {"id": "cv-summary", "kind": "summary", "title": "Summary"}
    assert len(profile["sections"]) == 5
    chosen = ok(
        tmp_path,
        "jobwatch_get_profile",
        {"sections": ["skill", "education"], "response_format": "detailed"},
    )
    assert [section["id"] for section in chosen["sections"]] == ["cv-skills", "cv-education-1"]
    assert chosen["sections"][0]["text"] == "Skills: Python, SQL and Airflow."


def test_get_profile_ignores_a_supplied_user_id(tmp_path: Path):
    save_example_job(tmp_path)
    plain = ok(tmp_path, "jobwatch_get_profile", {})
    assert ok(tmp_path, "jobwatch_get_profile", {"user_id": "profile-someone-else"}) == plain
    schema = listed_tools(tmp_path)["jobwatch_get_profile"].input_schema
    assert set(schema["properties"]) == {"sections", "response_format"}


def test_get_profile_omits_name_and_cv_text(tmp_path: Path):
    save_example_job(tmp_path)
    result = call(tmp_path, "jobwatch_get_profile", {"response_format": "detailed"})
    assert "Ada Example" not in text_of(result)
    assert not {"display_name", "cv_text"} & set(result.structured_content)


def test_read_tools_do_not_write(tmp_path: Path):
    application_id = prepared(tmp_path)
    job_id = JsonApplicationRepository(tmp_path / "applications").get(application_id).job_id
    before = files_in(tmp_path)
    results = call_in_session(
        make_server(tmp_path),
        [
            ("jobwatch_search_jobs", {"query": "python"}),
            ("jobwatch_get_job", {"job_id": job_id, "response_format": "detailed"}),
            ("jobwatch_get_job", {"job_id": "job-000000000000"}),
            ("jobwatch_get_profile", {"response_format": "detailed"}),
        ],
    )
    assert [result.is_error for result in results] == [False, False, True, False]
    assert files_in(tmp_path) == before


def test_read_tools_do_not_take_an_idempotency_key(tmp_path: Path):
    tools = listed_tools(tmp_path)
    for name in READ_TOOLS:
        assert "idempotency_key" not in tools[name].input_schema["properties"], name


def test_write_tool_requires_an_idempotency_key(tmp_path: Path):
    application_id = prepared(tmp_path)
    job_id = JsonApplicationRepository(tmp_path / "applications").get(application_id).job_id
    tools = listed_tools(tmp_path)
    for name in WRITE_TOOLS:
        assert "idempotency_key" in tools[name].input_schema["required"], name
    before = files_in(tmp_path)
    for name, arguments in (
        ("jobwatch_save_draft", {"job_id": job_id, "draft_text": DRAFT}),
        (
            "jobwatch_update_application",
            {"application_id": application_id, "new_status": "rejected"},
        ),
    ):
        assert "idempotency_key" in refused(tmp_path, name, arguments)
    assert files_in(tmp_path) == before


def test_blank_idempotency_key_is_refused(tmp_path: Path):
    application_id = prepared(tmp_path)
    job_id = JsonApplicationRepository(tmp_path / "applications").get(application_id).job_id
    before = files_in(tmp_path)
    for key in ("", "   ", "k" * 201):
        refused(tmp_path, "jobwatch_save_draft", draft_args(job_id, key))
        refused(
            tmp_path,
            "jobwatch_update_application",
            update_args(application_id, "rejected", key),
        )
    assert files_in(tmp_path) == before


def test_save_draft_returns_id_status_and_time(tmp_path: Path):
    job_id = save_example_job(tmp_path)
    saved = ok(tmp_path, "jobwatch_save_draft", draft_args(job_id))
    application_id = make_application_id(job_id)
    assert saved["draft_id"] == "draft-" + application_id.removeprefix("app-") + "-text"
    assert saved["application_id"] == application_id
    assert (saved["status"], saved["replayed"]) == ("draft", False)
    assert saved["saved_at"]
    stored = JsonDraftRepository(tmp_path / "drafts").get_text(saved["draft_id"])
    assert stored.text == DRAFT
    assert status_of(tmp_path, application_id) == ApplicationStatus.draft
    again = ok(tmp_path, "jobwatch_save_draft", draft_args(job_id))
    assert again == {**saved, "replayed": True}
    replaced = ok(tmp_path, "jobwatch_save_draft", draft_args(job_id, "key-new", "Second text."))
    assert replaced["draft_id"] == saved["draft_id"]
    assert JsonDraftRepository(tmp_path / "drafts").get_text(saved["draft_id"]).text == "Second text."


def test_save_draft_refuses_bad_text_and_unknown_job(tmp_path: Path):
    job_id = save_example_job(tmp_path)
    before = files_in(tmp_path)
    refused(tmp_path, "jobwatch_save_draft", draft_args(job_id, text="   "))
    refused(tmp_path, "jobwatch_save_draft", draft_args(job_id, text="a" * 10_001))
    for unknown in ("job-000000000000", "../../profile"):
        message = refused(tmp_path, "jobwatch_save_draft", draft_args(unknown))
        assert "jobwatch_search_jobs" in message
    assert files_in(tmp_path) == before


def test_save_draft_does_not_send(tmp_path: Path, monkeypatch):
    job_id = save_example_job(tmp_path)
    before = set(files_in(tmp_path))
    result = call_without_network(tmp_path, monkeypatch, "jobwatch_save_draft", draft_args(job_id))
    assert not result.is_error, text_of(result)
    application_id = make_application_id(job_id)
    assert status_of(tmp_path, application_id) == ApplicationStatus.draft
    assert set(files_in(tmp_path)) - before == {
        f"applications/{application_id}.json",
        f"drafts/{result.structured_content['draft_id']}.json",
        "audit.jsonl",
        "idempotency.json",
    }


def test_save_draft_keeps_the_code_assembled_letter(tmp_path: Path):
    application_id = prepared(tmp_path)
    job_id = JsonApplicationRepository(tmp_path / "applications").get(application_id).job_id
    letter_id = "draft-" + application_id.removeprefix("app-")
    letter_file = tmp_path / "drafts" / f"{letter_id}.json"
    review_file = tmp_path / "reviews" / f"{application_id}.json"
    letter_before, review_before = letter_file.read_bytes(), review_file.read_bytes()
    saved = ok(tmp_path, "jobwatch_save_draft", draft_args(job_id))
    assert saved["draft_id"] != letter_id
    assert letter_file.read_bytes() == letter_before
    assert review_file.read_bytes() == review_before
    assert JsonDraftRepository(tmp_path / "drafts").get(letter_id).letter.section_ids
    press_submit(tmp_path, application_id)
    assert status_of(tmp_path, application_id) == ApplicationStatus.submitted


def test_save_draft_is_refused_after_submit(tmp_path: Path):
    application_id = prepared(tmp_path)
    job_id = JsonApplicationRepository(tmp_path / "applications").get(application_id).job_id
    first = ok(tmp_path, "jobwatch_save_draft", draft_args(job_id))
    press_submit(tmp_path, application_id)
    before = files_in(tmp_path)
    message = refused(tmp_path, "jobwatch_save_draft", draft_args(job_id, "key-late", "Late."))
    assert "submitted" in message and "Nothing was written" in message
    assert files_in(tmp_path) == before
    # The first call did happen, so repeating it still answers with its result.
    assert ok(tmp_path, "jobwatch_save_draft", draft_args(job_id)) == {**first, "replayed": True}
    assert files_in(tmp_path) == before


def test_update_application_lists_valid_statuses(tmp_path: Path):
    application_id = prepared(tmp_path)
    message = refused(
        tmp_path, "jobwatch_update_application", update_args(application_id, "hired")
    )
    for status in ("draft", "submitted", "interview", "rejected", "offer"):
        assert status in message
    early = refused(
        tmp_path, "jobwatch_update_application", update_args(application_id, "interview")
    )
    assert "cannot change from draft to interview" in early
    assert "Mark as submitted" in early
    unknown = refused(
        tmp_path, "jobwatch_update_application", update_args("app-000000000000", "rejected")
    )
    assert "application_id does not exist" in unknown
    outside = refused(
        tmp_path, "jobwatch_update_application", update_args("../profile", "rejected")
    )
    assert "application_id does not exist" in outside


def test_update_application_moves_a_submitted_application(tmp_path: Path):
    application_id = prepared(tmp_path)
    press_submit(tmp_path, application_id)
    moved = ok(tmp_path, "jobwatch_update_application", update_args(application_id, "interview"))
    assert (moved["status"], moved["replayed"]) == ("interview", False)
    again = ok(tmp_path, "jobwatch_update_application", update_args(application_id, "interview"))
    assert again == {**moved, "replayed": True}
    assert status_of(tmp_path, application_id) == ApplicationStatus.interview
    row = audit_rows(tmp_path)[-1]
    assert (row.actor, row.action, row.from_status, row.to_status) == (
        "mcp-client",
        "update_application",
        "submitted",
        "interview",
    )


def test_update_application_rejects_submitted_without_the_button(tmp_path: Path):
    application_id = prepared(tmp_path)
    before = files_in(tmp_path)
    message = refused(
        tmp_path, "jobwatch_update_application", update_args(application_id, "submitted")
    )
    assert "Mark as submitted button" in message
    assert status_of(tmp_path, application_id) == ApplicationStatus.draft
    assert files_in(tmp_path) == before


def test_submitted_does_not_send_out(tmp_path: Path, monkeypatch):
    application_id = prepared(tmp_path)
    before = files_in(tmp_path)
    result = call_without_network(
        tmp_path,
        monkeypatch,
        "jobwatch_update_application",
        update_args(application_id, "submitted"),
    )
    assert result.is_error
    assert "Mark as submitted button" in text_of(result)
    assert files_in(tmp_path) == before


def test_same_key_with_different_content_writes_nothing(tmp_path: Path):
    job_id = save_example_job(tmp_path)
    saved = ok(tmp_path, "jobwatch_save_draft", draft_args(job_id, "shared"))
    before = files_in(tmp_path)
    for name, arguments in (
        ("jobwatch_save_draft", draft_args(job_id, "shared", "Other text.")),
        (
            "jobwatch_update_application",
            update_args(saved["application_id"], "rejected", "shared"),
        ),
    ):
        assert "nothing was written" in refused(tmp_path, name, arguments)
    assert files_in(tmp_path) == before


def test_tool_key_cannot_block_the_submit_button(tmp_path: Path):
    application_id = prepared(tmp_path)
    job_id = JsonApplicationRepository(tmp_path / "applications").get(application_id).job_id
    button_key = f"submit-{application_id}"
    ok(tmp_path, "jobwatch_save_draft", draft_args(job_id, button_key))
    refused(
        tmp_path,
        "jobwatch_update_application",
        update_args(application_id, "submitted", button_key),
    )
    press_submit(tmp_path, application_id)
    assert status_of(tmp_path, application_id) == ApplicationStatus.submitted
    stored = json.loads((tmp_path / "idempotency.json").read_text(encoding="utf-8"))
    assert set(stored) == {f"mcp:{button_key}", button_key}


def test_tool_errors_do_not_leak_internal_details(tmp_path: Path):
    application_id = prepared(tmp_path)
    job_id = JsonApplicationRepository(tmp_path / "applications").get(application_id).job_id
    (tmp_path / "profile.json").write_text("{broken", encoding="utf-8")
    profile = refused(tmp_path, "jobwatch_get_profile", {})
    assert "profile.json" in profile
    (tmp_path / "jobs" / f"{job_id}.json").write_text("{broken", encoding="utf-8")
    posting = refused(tmp_path, "jobwatch_get_job", {"job_id": job_id})
    assert "cannot be read" in posting
    (tmp_path / "applications" / f"{application_id}.json").write_text("{broken", encoding="utf-8")
    crash = refused(
        tmp_path, "jobwatch_update_application", update_args(application_id, "rejected")
    )
    assert crash == "Error executing tool jobwatch_update_application"
    for message in (profile, posting, crash):
        assert str(tmp_path) not in message
        assert tmp_path.name not in message
        assert "Traceback" not in message


def test_rate_limit_refuses_the_next_call(tmp_path: Path):
    save_example_job(tmp_path)
    now = [0.0]
    default = RateLimit()
    assert (default.calls, default.seconds) == (120, 60.0)
    server = make_server(tmp_path, RateLimit(calls=2, seconds=60.0, clock=lambda: now[0]))
    search = ("jobwatch_search_jobs", {"query": ""})
    first, second, third = call_in_session(server, [search, search, search])
    assert (first.is_error, second.is_error, third.is_error) == (False, False, True)
    assert "Too many tool calls" in text_of(third)
    now[0] = 60.0
    assert not call_in_session(server, [search])[0].is_error
