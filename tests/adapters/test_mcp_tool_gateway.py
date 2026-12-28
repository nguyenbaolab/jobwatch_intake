"""Layer: test.
Role: The chat's MCP client gives up after a timeout and ignores proxy variables.
Depends on: adapters and uvicorn.
"""

import socket
import time
from pathlib import Path

import pytest

from jobwatch_intake.adapters.outbound.mcp_tool_gateway import McpToolGateway
from jobwatch_intake.application.chat import CHAT_TOOLS, ToolGatewayError
from tests.chat_setup import free_port, running
from tests.review_setup import make_web, prepared


def test_gateway_reports_a_timeout_as_a_gateway_error():
    # A socket that takes the connection and never answers.
    with socket.socket() as silent:
        silent.bind(("127.0.0.1", 0))
        silent.listen(8)
        gateway = McpToolGateway(f"http://127.0.0.1:{silent.getsockname()[1]}/mcp", timeout=0.5)
        started = time.monotonic()
        with pytest.raises(ToolGatewayError, match="timed out"):
            gateway.call("jobwatch_search_jobs", {"query": ""})
        with pytest.raises(ToolGatewayError):
            gateway.list_tools()
        assert time.monotonic() - started < 10


def test_gateway_ignores_proxy_variables(tmp_path: Path, monkeypatch):
    prepared(tmp_path)
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:1")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    port = free_port()
    with running(make_web(tmp_path, port), port):
        gateway = McpToolGateway(f"http://127.0.0.1:{port}/mcp")
        tools = gateway.list_tools()
        outcome = gateway.call("jobwatch_search_jobs", {"query": "python"})
        refused = gateway.call("jobwatch_get_job", {"job_id": "job-000000000000"})
    assert {tool.name for tool in tools} == CHAT_TOOLS
    assert {tool.name for tool in tools if tool.read_only} == {
        "jobwatch_search_jobs",
        "jobwatch_get_job",
        "jobwatch_get_profile",
    }
    assert not outcome.is_error and outcome.structured["total"] == 1
    assert refused.is_error and "jobwatch_search_jobs" in refused.text
