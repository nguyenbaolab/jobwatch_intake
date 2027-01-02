"""Layer: test.
Role: The chat screen over a real local server: tools go through MCP, writes need POST and CSRF,
and an external model does not get the profile.
Depends on: adapters, uvicorn, and httpx2.
"""

import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx2

from jobwatch_intake.adapters.inbound.chat_web import ChatScreen, render_chat
from jobwatch_intake.adapters.outbound.openai_chat_model import OpenAiChatModel
from jobwatch_intake.application.chat import (
    CHAT_TOOLS,
    CalledTool,
    ChatReply,
    Conversation,
    ToolOutcome,
    Turn,
    allowed_tools,
)
from tests.chat_setup import Browser, ScriptedChatModel, chatting, free_port, hidden
from tests.mcp_setup import audit_rows
from tests.review_setup import prepared

ROOT = Path(__file__).resolve().parents[2]


def job_id_of(data_dir: Path) -> str:
    return next((data_dir / "jobs").glob("job-*.json")).stem


def test_chat_lists_the_tools_that_were_called(tmp_path: Path):
    prepared(tmp_path)
    job_id = job_id_of(tmp_path)
    with chatting(tmp_path) as browser:
        page = browser.send("search data")
        assert "<strong>jobwatch_search_jobs</strong>: ok" in page
        assert "&quot;query&quot;: &quot;data&quot;" in page
        assert job_id in page and "Junior Data Engineer" in page
        page = browser.send(f"show {job_id}")
        assert "<strong>jobwatch_get_job</strong>: ok" in page
    # A model that only says it used a tool adds nothing to the list.
    boast = ScriptedChatModel(ChatReply("I called jobwatch_save_draft and it worked."))
    with chatting(tmp_path, boast) as browser:
        page = browser.send("save something")
        assert "No tool was called." in page
        assert "<strong>jobwatch_save_draft</strong>" not in page


def test_chat_calls_tools_through_mcp(tmp_path: Path):
    prepared(tmp_path)
    job_id = job_id_of(tmp_path)
    seen: list[tuple[str, str, str]] = []

    def recording(app):
        async def wrapped(scope, receive, send):
            if scope["type"] == "http" and scope["path"] == "/mcp":
                headers = dict(scope["headers"])
                seen.append(
                    (
                        scope["method"],
                        headers.get(b"mcp-method", b"").decode(),
                        headers.get(b"mcp-name", b"").decode(),
                    )
                )
            await app(scope, receive, send)

        return wrapped

    with chatting(tmp_path, wrap=recording) as browser:
        browser.send("search data")
        assert ("POST", "tools/call", "jobwatch_search_jobs") in seen
        browser.send(f"save draft {job_id}: Hello from the chat.")
        assert ("POST", "tools/call", "jobwatch_save_draft") not in seen
        browser.confirm()
    assert ("POST", "tools/call", "jobwatch_save_draft") in seen
    assert [row.actor for row in audit_rows(tmp_path) if row.action == "save_draft"] == [
        "mcp-client"
    ]
    # Only the MCP adapter puts this prefix on a stored key.
    keys = json.loads((tmp_path / "idempotency.json").read_text(encoding="utf-8"))
    assert "mcp:chat-" in json.dumps(keys)


def test_confirm_needs_post_and_csrf(tmp_path: Path):
    prepared(tmp_path)
    job_id = job_id_of(tmp_path)

    def drafts() -> list:
        return list((tmp_path / "drafts").glob("*-text.json"))

    with chatting(tmp_path) as browser:
        page = browser.send(f"save draft {job_id}: Hello.")
        proposal = hidden(page, "proposal_id")
        for path in ("/chat/confirm", "/chat/cancel", "/chat/reset"):
            assert browser.http.get(path, params={"proposal_id": proposal}).status_code == 405
        for data in ({"proposal_id": proposal}, {"proposal_id": proposal, "csrf_token": "no"}):
            assert browser.http.post("/chat/confirm", data=data).status_code == 403
        assert browser.http.post("/chat", data={"message": "search"}).status_code == 403
        # Another browser with its own token cannot confirm this one's proposal.
        other = Browser(str(browser.http.base_url))
        assert other.post("/chat/confirm", {"proposal_id": proposal}).status_code == 409
        other.close()
        assert browser.post("/chat/confirm", {"proposal_id": "stale"}).status_code == 409
        assert drafts() == []
        browser.open()
        page = browser.confirm()
        assert "Done after your Confirm." in page
        assert "Confirm this write" not in page
        assert browser.post("/chat/confirm", {"proposal_id": proposal}).status_code == 409
    assert len(drafts()) == 1
    assert [row.action for row in audit_rows(tmp_path)].count("save_draft") == 1


def test_chat_refuses_a_foreign_host(tmp_path: Path):
    prepared(tmp_path)
    with chatting(tmp_path) as browser:
        assert browser.http.get("/chat", headers={"host": "evil.example"}).status_code == 400
        response = browser.http.post(
            "/chat",
            data={"csrf_token": hidden(browser.page, "csrf_token"), "message": "search"},
            headers={"host": "evil.example"},
        )
        assert response.status_code == 400
    assert not (tmp_path / "chat_log.jsonl").exists()


class StubModel(BaseHTTPRequestHandler):
    """An OpenAI-style server that asks for the profile, then answers."""

    requests: list = []

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.requests.append(payload)
        if payload["messages"][-1]["role"] == "user":
            message = {
                "content": None,
                "tool_calls": [
                    {
                        "id": "call-1",
                        "type": "function",
                        "function": {"name": "jobwatch_get_profile", "arguments": "{}"},
                    }
                ],
            }
        else:
            message = {"content": "That is all."}
        body = json.dumps({"model": "stub", "choices": [{"message": message}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def chat_with_stub(data_dir: Path, *flags: str) -> tuple[list, str]:
    """Run `review --real-llm` against the stub and ask one thing in the chat."""
    StubModel.requests = []
    stub = ThreadingHTTPServer(("127.0.0.1", 0), StubModel)
    threading.Thread(target=stub.serve_forever, daemon=True).start()
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")
    env["JOBWATCH_LLM_BASE_URL"] = f"http://127.0.0.1:{stub.server_address[1]}"
    env.pop("JOBWATCH_LLM_API_KEY", None)
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        env.pop(name, None)
    env["NO_PROXY"] = "127.0.0.1"
    port = free_port()
    process = subprocess.Popen(
        [sys.executable, "-m", "jobwatch_intake", "review", "--data", str(data_dir)]
        + ["--port", str(port), "--real-llm", *flags],
        cwd=ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 30
        while True:
            assert process.poll() is None
            try:
                browser = Browser(f"http://127.0.0.1:{port}")
                break
            except httpx2.TransportError:
                assert time.monotonic() < deadline, "review did not start"
                time.sleep(0.1)
        page = browser.send("who am I?")
        browser.close()
    finally:
        process.terminate()
        process.wait(timeout=10)
        stub.shutdown()
        stub.server_close()
    return StubModel.requests, page


def offered(request: dict) -> set[str]:
    return {tool["function"]["name"] for tool in request["tools"]}


def test_real_model_does_not_get_the_profile_tool_by_default(tmp_path: Path):
    assert allowed_tools(model_is_external=False, share_profile=False) == CHAT_TOOLS
    assert allowed_tools(True, True) == CHAT_TOOLS
    assert allowed_tools(True, False) == CHAT_TOOLS - {"jobwatch_get_profile"}
    prepared(tmp_path)

    requests, page = chat_with_stub(tmp_path)
    assert offered(requests[0]) == CHAT_TOOLS - {"jobwatch_get_profile"}
    # Asking for it anyway runs nothing, and no CV text reaches the model.
    assert "there is no tool with that name" in page
    assert "years_experience" not in json.dumps(requests)
    assert "not offered the profile tool" in page

    requests, page = chat_with_stub(tmp_path, "--share-profile")
    assert offered(requests[0]) == CHAT_TOOLS
    assert "<strong>jobwatch_get_profile</strong>: ok" in page
    assert "years_experience" in json.dumps(requests[1])


def test_broken_characters_from_the_model_do_not_break_the_page(tmp_path: Path):
    body = {"choices": [{"message": {"content": "broken \ud800 text"}}]}
    model = OpenAiChatModel(post=lambda *_args: json.dumps(body).encode())
    prepared(tmp_path)
    with chatting(tmp_path, model) as browser:
        assert "broken ? text" in browser.send("hello")
        # The stored turn renders again, and the session still works.
        assert browser.http.get("/chat").status_code == 200
        assert browser.send("again").count("broken ? text") == 2


def test_a_confirm_with_no_answer_is_shown_as_a_tool_call(tmp_path: Path):
    call = CalledTool(
        ToolOutcome("jobwatch_save_draft", {"job_id": "job-0123456789ab"}, True, "no answer"),
        confirmed=True,
        answered=False,
    )
    conversation = Conversation(turns=[Turn(id="t1", user_text="save", calls=[call])])
    page = render_chat(ChatScreen("m", True), conversation, "token")
    assert "<strong>jobwatch_save_draft</strong>: no answer · after your Confirm" in page
    assert "No tool was called" not in page


def test_hidden_characters_are_written_out_in_the_history():
    # A right-to-left override and a zero width space: built here so no file holds them.
    hidden_text = "a" + chr(0x202E) + "b" + chr(0x200B)
    outcome = ToolOutcome("jobwatch_get_job", {"q": hidden_text}, False, "", {"t": hidden_text})
    failed = ToolOutcome("jobwatch_get_job", {}, True, hidden_text)
    turn = Turn(
        id="t",
        user_text=hidden_text,
        calls=[CalledTool(outcome), CalledTool(failed)],
        reply=hidden_text,
    )
    page = render_chat(ChatScreen("m", True), Conversation(turns=[turn]), "token")
    assert chr(0x202E) not in page and chr(0x200B) not in page
    assert page.count("a[U+202E]b[U+200B]") == 5
