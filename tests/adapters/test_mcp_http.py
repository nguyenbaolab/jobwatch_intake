"""Layer: test.
Role: /mcp over real HTTP on 127.0.0.1: protocol version, no session, Origin and Host checks,
beside the review screen.
Depends on: adapters, uvicorn, and the MCP SDK client.
"""

import socket
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import anyio
import httpx2
import pytest
import uvicorn
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from jobwatch_intake.adapters.outbound.json_application_repository import JsonApplicationRepository
from tests.mcp_setup import audit_rows, text_of
from tests.review_setup import make_web, prepared

MODERN = "2026-07-28"


@dataclass(frozen=True)
class Served:
    base: str
    port: int
    data_dir: Path
    application_id: str
    job_id: str

    @property
    def url(self) -> str:
        return f"{self.base}/mcp"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def served(tmp_path: Path):
    application_id = prepared(tmp_path)
    job_id = JsonApplicationRepository(tmp_path / "applications").get(application_id).job_id
    port = free_port()
    server = uvicorn.Server(
        uvicorn.Config(make_web(tmp_path, port), host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert thread.is_alive() and time.monotonic() < deadline, "the server did not start"
        time.sleep(0.02)
    yield Served(f"http://127.0.0.1:{port}", port, tmp_path, application_id, job_id)
    server.should_exit = True
    thread.join(timeout=10)


@asynccontextmanager
async def connected(url: str, mode: str = "auto", seen: list | None = None):
    async def record(response: httpx2.Response) -> None:
        if seen is not None:
            seen.append(response.headers)

    # trust_env=False keeps a proxy variable from diverting a loopback call.
    async with httpx2.AsyncClient(
        trust_env=False, timeout=10, event_hooks={"response": [record]}
    ) as http:
        transport = streamable_http_client(url, http_client=http)
        async with Client(transport, mode=mode, read_timeout_seconds=10) as client:
            yield client


def session_of(url: str, mode: str) -> tuple[str, int, list]:
    async def go():
        seen: list = []
        async with connected(url, mode, seen) as client:
            listed = await client.list_tools()
            await client.call_tool("jobwatch_search_jobs", {"query": ""})
            return client.protocol_version, len(listed.tools), seen

    return anyio.run(go)


def list_request(served: Served, headers: dict[str, str]) -> httpx2.Response:
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/list",
        "params": {
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": MODERN,
                "io.modelcontextprotocol/clientCapabilities": {},
            }
        },
    }
    base_headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": MODERN,
        "Mcp-Method": "tools/list",
    }
    with httpx2.Client(trust_env=False, timeout=10) as http:
        return http.post(served.url, json=body, headers={**base_headers, **headers})


def test_server_speaks_2026_07_28_without_a_session_id(served: Served):
    version, tools, seen = session_of(served.url, "auto")
    assert (version, tools) == (MODERN, 5)
    assert seen
    assert not any("mcp-session-id" in headers for headers in seen)


def test_legacy_client_gets_no_session_id(served: Served):
    version, tools, seen = session_of(served.url, "legacy")
    assert version != MODERN and tools == 5
    assert seen
    assert not any("mcp-session-id" in headers for headers in seen)


def test_foreign_origin_is_refused(served: Served):
    assert list_request(served, {}).status_code == 200
    for origin in (served.base, f"http://localhost:{served.port}"):
        assert list_request(served, {"Origin": origin}).status_code == 200
    assert list_request(served, {"Origin": "http://evil.example"}).status_code == 403


def test_origin_from_another_local_port_is_refused(served: Served):
    other = f"http://127.0.0.1:{served.port + 1}"
    assert list_request(served, {"Origin": other}).status_code == 403


def test_foreign_host_is_refused(served: Served):
    # The web app refuses a foreign name; the MCP transport refuses a wrong port.
    assert list_request(served, {"Host": "evil.example"}).status_code == 400
    assert list_request(served, {"Host": f"127.0.0.1:{served.port + 1}"}).status_code == 421


def test_review_screen_still_works_beside_mcp(served: Served):
    with httpx2.Client(base_url=served.base, trust_env=False, timeout=10) as http:
        assert http.get("/").status_code == 200
        assert http.get("/mcp").status_code == 405
        assert http.get("/nothing-here").status_code == 404
        page = http.get(f"/applications/{served.application_id}")
        assert page.headers["x-frame-options"] == "DENY"
        marker = "name='csrf_token' value='"
        start = page.text.index(marker) + len(marker)
        token = page.text[start : page.text.index("'", start)]
        done = http.post(
            f"/applications/{served.application_id}/submit",
            data={"csrf_token": token},
            follow_redirects=True,
        )
        assert done.status_code == 200
        assert "Status: submitted" in done.text


def test_all_five_tools_work_over_http(served: Served):
    async def go():
        async with connected(served.url) as client:
            results = [
                await client.call_tool(name, arguments)
                for name, arguments in (
                    ("jobwatch_search_jobs", {"query": "python"}),
                    ("jobwatch_get_job", {"job_id": served.job_id}),
                    ("jobwatch_get_profile", {}),
                    (
                        "jobwatch_save_draft",
                        {"job_id": served.job_id, "draft_text": "Hi.", "idempotency_key": "a"},
                    ),
                    (
                        "jobwatch_update_application",
                        {
                            "application_id": served.application_id,
                            "new_status": "submitted",
                            "idempotency_key": "b",
                        },
                    ),
                )
            ]
        return results

    *done, submitted = anyio.run(go)
    assert [result.is_error for result in done] == [False] * 4, [text_of(r) for r in done]
    assert submitted.is_error and "Mark as submitted" in text_of(submitted)


def test_concurrent_calls_with_one_key_store_one_draft(served: Served):
    arguments = {"job_id": served.job_id, "draft_text": "Same.", "idempotency_key": "one"}
    results = []

    async def go():
        async with connected(served.url) as client:

            async def save() -> None:
                results.append(await client.call_tool("jobwatch_save_draft", arguments))

            async with anyio.create_task_group() as group:
                for _ in range(8):
                    group.start_soon(save)

    anyio.run(go)
    assert [result.is_error for result in results] == [False] * 8
    contents = [result.structured_content for result in results]
    assert sorted(content["replayed"] for content in contents) == [False] + [True] * 7
    assert len({content["saved_at"] for content in contents}) == 1
    assert len(list((served.data_dir / "drafts").glob("*-text.json"))) == 1
    assert [row.action for row in audit_rows(served.data_dir)].count("save_draft") == 1
