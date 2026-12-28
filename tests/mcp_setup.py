"""Call the MCP tools of a temp data directory, in memory, and read what they wrote."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import anyio
from fastapi.testclient import TestClient
from mcp import Client

from jobwatch_intake.adapters.outbound.json_audit_log import JsonAuditLog
from tests.review_setup import make_app, make_server

BASE = "http://127.0.0.1"


def call_in_session(server, calls: list[tuple[str, dict[str, Any]]]) -> list:
    async def go():
        async with Client(server) as client:
            return [await client.call_tool(name, arguments) for name, arguments in calls]

    return anyio.run(go)


def call(data_dir: Path, name: str, arguments: dict[str, Any], server=None):
    return call_in_session(server or make_server(data_dir), [(name, arguments)])[0]


def ok(data_dir: Path, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    result = call(data_dir, name, arguments)
    assert not result.is_error, text_of(result)
    return result.structured_content


def refused(data_dir: Path, name: str, arguments: dict[str, Any]) -> str:
    result = call(data_dir, name, arguments)
    assert result.is_error, result.structured_content
    return text_of(result)


def text_of(result) -> str:
    return "\n".join(block.text for block in result.content)


def listed_tools(data_dir: Path) -> dict[str, Any]:
    async def go():
        async with Client(make_server(data_dir)) as client:
            return await client.list_tools()

    return {tool.name: tool for tool in anyio.run(go).tools}


def files_in(data_dir: Path) -> dict[str, bytes]:
    return {
        path.relative_to(data_dir).as_posix(): path.read_bytes()
        for path in data_dir.rglob("*")
        if path.is_file()
    }


def audit_rows(data_dir: Path):
    return JsonAuditLog(data_dir / "audit.jsonl").list_all()


def press_submit(data_dir: Path, application_id: str) -> None:
    """Open the review screen and press Mark as submitted, as a person would."""
    client = TestClient(make_app(data_dir), base_url=BASE)
    page = client.get(f"/applications/{application_id}")
    marker = "name='csrf_token' value='"
    start = page.text.index(marker) + len(marker)
    token = page.text[start : page.text.index("'", start)]
    response = client.post(
        f"/applications/{application_id}/submit",
        data={"csrf_token": token, "idempotency_key": f"submit-{application_id}"},
        follow_redirects=True,
    )
    assert response.status_code == 200, response.text
