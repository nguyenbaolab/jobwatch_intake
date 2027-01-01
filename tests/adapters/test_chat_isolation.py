"""Layer: test.
Role: Two people using the chat cannot see or act on each other's things.

There is no login. A "user" here is one server over its own data directory; two browsers on one
server are one user with two separate conversations.
Depends on: adapters, uvicorn, and the MCP server of temp data directories.
"""

from contextlib import contextmanager
from pathlib import Path

from jobwatch_intake.adapters.outbound.json_job_repository import JsonJobRepository
from tests.chat_setup import (
    Browser,
    ScriptedChatModel,
    asks,
    chatting,
    free_port,
    hidden,
    make_chat_web,
    running,
)
from tests.mcp_setup import files_in
from tests.review_setup import prepared, save_example_job

SECRET = "PRIVATE-NOTE-OF-PERSON-A"


def save(job_id: str, text: str):
    return asks(("jobwatch_save_draft", {"job_id": job_id, "draft_text": text}))


@contextmanager
def second_browser(first: Browser):
    other = Browser(str(first.http.base_url))
    try:
        yield other
    finally:
        other.close()


def test_another_browser_sees_no_conversation_and_cannot_confirm(tmp_path: Path):
    job_id = save_example_job(tmp_path)
    with chatting(tmp_path, ScriptedChatModel(save(job_id, SECRET))) as first:
        first.send(f"save {SECRET}")
        proposal = hidden(first.page, "proposal_id")
        before = files_in(tmp_path)
        with second_browser(first) as other:
            assert SECRET not in other.open()
            for path in ("/chat/confirm", "/chat/cancel"):
                assert other.post(path, {"proposal_id": proposal}).status_code == 409
            assert SECRET not in other.page
            other.post("/chat/reset", {})
        assert files_in(tmp_path) == before
        assert "Confirm this write" in first.open()


def test_another_browsers_token_is_refused(tmp_path: Path):
    job_id = save_example_job(tmp_path)
    with chatting(tmp_path, ScriptedChatModel(save(job_id, SECRET))) as first:
        first.send("save")
        before = files_in(tmp_path)
        with second_browser(first) as other:
            response = first.http.post(
                "/chat/confirm",
                data={
                    "csrf_token": hidden(other.page, "csrf_token"),
                    "proposal_id": hidden(first.page, "proposal_id"),
                },
            )
        assert response.status_code == 403
        assert files_in(tmp_path) == before


def test_one_persons_chat_reaches_only_their_own_data(tmp_path: Path):
    a, b = tmp_path / "a", tmp_path / "b"
    application_a = prepared(a)
    job_a = next(iter(JsonJobRepository(a / "jobs").list_all())).id
    save_example_job(b, "ohjelmistokehittaja-tampere.txt")
    before = files_in(a)
    model = ScriptedChatModel(
        asks(
            ("jobwatch_get_job", {"job_id": job_a}),
            ("jobwatch_get_job", {"job_id": f"../../a/jobs/{job_a}"}),
            ("jobwatch_search_jobs", {"query": ""}),
        ),
        asks(
            (
                "jobwatch_update_application",
                {"application_id": application_a, "new_status": "interview"},
            )
        ),
    )
    with chatting(b, model) as person_b:
        page = person_b.send("show everything of the other person")
        assert "That job_id does not exist" in page
        page = person_b.confirm()
        assert "That application_id does not exist" in page
    assert files_in(a) == before


def test_two_servers_in_one_browser_keep_their_own_sessions(tmp_path: Path):
    """Cookies ignore the port: with one cookie name the second server replaced the first's."""
    a, b = tmp_path / "a", tmp_path / "b"
    job_id = save_example_job(a)
    save_example_job(b)
    port_a, port_b = free_port(), free_port()
    app_a = make_chat_web(a, port_a, ScriptedChatModel(save(job_id, SECRET)))
    app_b = make_chat_web(b, port_b)
    with running(app_a, port_a), running(app_b, port_b):
        browser = Browser(f"http://127.0.0.1:{port_a}")
        try:
            browser.send("save")
            assert SECRET not in browser.http.get(f"http://127.0.0.1:{port_b}/chat").text
            assert len(browser.http.cookies) == 2
            assert "Confirm this write" in browser.open()
        finally:
            browser.close()


def test_pages_with_private_text_are_not_cached(tmp_path: Path):
    application_id = prepared(tmp_path)
    with chatting(tmp_path) as browser:
        for path in ("/chat", "/", f"/applications/{application_id}"):
            assert browser.http.get(path).headers["cache-control"] == "no-store", path
