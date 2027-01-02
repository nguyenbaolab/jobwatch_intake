"""Scripted chat models and a real local server for the chat tests. Does not import composition."""

from __future__ import annotations

import socket
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator

import httpx2
import uvicorn

from jobwatch_intake.adapters.inbound.chat_web import ChatScreen, add_chat_routes
from jobwatch_intake.adapters.inbound.mcp_server import mcp_lifespan, mount_mcp
from jobwatch_intake.adapters.inbound.web_common import sessions_for_port
from jobwatch_intake.adapters.outbound.demo_chat_model import COMMANDS, DemoChatModel
from jobwatch_intake.adapters.outbound.json_chat_log import JsonChatLog
from jobwatch_intake.adapters.outbound.mcp_tool_gateway import McpToolGateway
from jobwatch_intake.adapters.outbound.system_clock import SystemClock
from jobwatch_intake.application.chat import (
    CHAT_TOOLS,
    PROFILE_TOOL,
    CancelToolCall,
    ChatReply,
    ConfirmToolCall,
    RunChatTurn,
    ToolRequest,
)
from tests.review_setup import make_app, make_server


def asks(*requests: tuple[str, dict], text: str = "") -> ChatReply:
    """A model reply that asks for these tools."""
    return ChatReply(
        text,
        tuple(
            ToolRequest(f"call-{time.monotonic_ns()}-{index}", name, arguments)
            for index, (name, arguments) in enumerate(requests)
        ),
    )


class ScriptedChatModel:
    """Give the next scripted reply. A step may be a function of the messages, or an error."""

    name = "scripted"

    def __init__(self, *steps):
        self._steps = list(steps)
        self.seen: list[tuple[list, list]] = []

    def reply(self, messages, tools) -> ChatReply:
        self.seen.append((list(messages), list(tools)))
        step = self._steps.pop(0) if self._steps else ChatReply("done")
        if isinstance(step, Exception):
            raise step
        return step(messages) if callable(step) else step


class ListLog:
    def __init__(self):
        self.events: list = []

    def record(self, event) -> None:
        self.events.append(event)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextmanager
def running(app, port: int) -> Iterator[None]:
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert thread.is_alive() and time.monotonic() < deadline, "the server did not start"
        time.sleep(0.02)
    try:
        yield
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def make_chat_web(
    data_dir: Path,
    port: int,
    model=None,
    allowed: frozenset[str] = CHAT_TOOLS,
    checkpoints=None,
    agent: str = "loop",
):
    """The same wiring as composition.make_web_app, with a model the test chooses."""
    model = model or DemoChatModel()
    server = make_server(data_dir)
    sessions = sessions_for_port(port)
    app = make_app(data_dir, lifespan=mcp_lifespan(server), sessions=sessions)
    gateway = McpToolGateway(f"http://127.0.0.1:{port}/mcp")
    log = JsonChatLog(data_dir / "chat_log.jsonl")
    clock = SystemClock()
    screen = ChatScreen(model.name, PROFILE_TOOL in allowed, COMMANDS)
    run = RunChatTurn(model, gateway, log, clock, allowed)
    confirm, cancel, forget = ConfirmToolCall(gateway, log, clock), CancelToolCall(), None
    if agent == "langgraph":
        from jobwatch_intake.adapters.outbound.langgraph_chat import (
            GraphCancel,
            GraphConfirm,
            LangGraphChatAgent,
        )

        graph = LangGraphChatAgent(run, confirm, cancel)
        run, confirm, cancel = graph, GraphConfirm(graph), GraphCancel(graph)
        forget = graph.forget
    add_chat_routes(app, sessions, screen, run, confirm, cancel, checkpoints, forget)
    mount_mcp(app, server, port)
    return app


def hidden(html: str, name: str) -> str:
    marker = f"name='{name}' value='"
    start = html.index(marker) + len(marker)
    return html[start : html.index("'", start)]


class Browser:
    """One person at the chat page: it keeps the cookie and reads the CSRF token off the page."""

    def __init__(self, base: str):
        self.http = httpx2.Client(base_url=base, trust_env=False, timeout=30)
        self.page = ""
        self.open()

    def open(self) -> str:
        self.page = self.http.get("/chat").text
        return self.page

    def post(self, path: str, data: dict) -> httpx2.Response:
        data = {"csrf_token": hidden(self.page, "csrf_token"), **data}
        response = self.http.post(path, data=data, follow_redirects=True)
        if response.status_code in (200, 409):
            self.page = response.text
        return response

    def send(self, message: str) -> str:
        response = self.post("/chat", {"message": message})
        assert response.status_code == 200, response.text
        return self.page

    def confirm(self) -> str:
        response = self.post("/chat/confirm", {"proposal_id": hidden(self.page, "proposal_id")})
        assert response.status_code == 200, response.text
        return self.page

    def close(self) -> None:
        self.http.close()


@contextmanager
def chatting(
    data_dir: Path, model=None, allowed: frozenset[str] = CHAT_TOOLS, wrap: Callable | None = None
) -> Iterator[Browser]:
    port = free_port()
    app = make_chat_web(data_dir, port, model, allowed)
    with running(wrap(app) if wrap else app, port):
        browser = Browser(f"http://127.0.0.1:{port}")
        try:
            yield browser
        finally:
            browser.close()
