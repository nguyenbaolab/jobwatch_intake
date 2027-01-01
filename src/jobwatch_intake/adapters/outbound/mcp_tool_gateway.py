"""Layer: adapters.outbound.
Role: The chat's way to the tools: an MCP client over Streamable HTTP. It opens one connection per
request, ignores proxy variables, and gives up after a timeout.
Depends on: the standard library, anyio, httpx2, the MCP SDK, and application.

The calls block, so they must not run on the event loop that serves the server.
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable, TypeVar

import anyio
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import RequestTimeoutError

from jobwatch_intake.application.chat import ToolGatewayError, ToolOutcome, ToolSpec

TOOL_TIMEOUT_SECONDS = 10.0

Result = TypeVar("Result")


def _reason(error: BaseException) -> str:
    """A short cause without paths or addresses. Task groups wrap the error that matters."""
    if isinstance(error, BaseExceptionGroup):
        return _reason(error.exceptions[0])
    if isinstance(error, (TimeoutError, RequestTimeoutError, httpx2.TimeoutException)):
        return "timed out"
    return type(error).__name__


class McpToolGateway:
    def __init__(self, server: str | Any, timeout: float = TOOL_TIMEOUT_SECONDS):
        """server is the /mcp URL, or a server object in this process (used by the eval)."""
        self._server = server
        self._timeout = timeout

    def _run(self, action: Callable[[Client], Awaitable[Result]]) -> Result:
        async def go() -> Result:
            with anyio.fail_after(self._timeout):
                if not isinstance(self._server, str):
                    async with Client(self._server, read_timeout_seconds=self._timeout) as client:
                        return await action(client)
                async with httpx2.AsyncClient(trust_env=False, timeout=self._timeout) as http:
                    transport = streamable_http_client(self._server, http_client=http)
                    async with Client(transport, read_timeout_seconds=self._timeout) as client:
                        return await action(client)

        try:
            return anyio.run(go)
        except Exception as exc:
            raise ToolGatewayError(_reason(exc)) from exc

    def list_tools(self) -> tuple[ToolSpec, ...]:
        async def action(client: Client) -> Any:
            return await client.list_tools()

        return tuple(
            ToolSpec(
                name=tool.name,
                description=tool.description or "",
                input_schema=dict(tool.input_schema),
                read_only=bool(tool.annotations and tool.annotations.read_only_hint is True),
            )
            for tool in self._run(action).tools
        )

    def call(self, name: str, arguments: dict[str, Any]) -> ToolOutcome:
        async def action(client: Client) -> Any:
            return await client.call_tool(name, arguments)

        result = self._run(action)
        return ToolOutcome(
            name=name,
            arguments=arguments,
            is_error=bool(result.is_error),
            text="\n".join(
                block.text for block in result.content if getattr(block, "text", None) is not None
            ),
            structured=result.structured_content,
        )
