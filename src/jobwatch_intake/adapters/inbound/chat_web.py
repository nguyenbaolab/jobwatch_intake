"""Layer: adapters.inbound.
Role: The chat screen. It shows which tools ran, from the results the app got, asks the person to
confirm every write, and renders all text as plain escaped text: no markdown, links, or images.
Depends on: the standard library, application, FastAPI, and web_common.

The handlers are plain functions, so a turn runs in a worker thread and can call back into /mcp of
the same server.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from typing import Any, Sequence

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response

from jobwatch_intake.adapters.inbound.web_common import (
    Session,
    Sessions,
    escape,
    page,
    read_form,
    visible,
)
from jobwatch_intake.application.chat import (
    CalledTool,
    CancelToolCall,
    ConfirmToolCall,
    Conversation,
    MessageRefused,
    NothingWaiting,
    PendingCall,
    RunChatTurn,
    SkippedTool,
    Turn,
)

# No script, no image, no outside request; forms post only to this server.
CONTENT_SECURITY_POLICY = "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'"
# Where the browser lands after a post: at the newest turn and the message box.
AFTER_POST = "/chat#end"


@dataclass(frozen=True)
class ChatScreen:
    """What the page says about the model it talks to."""

    model_name: str
    offers_profile: bool
    commands: tuple[str, ...] = ()


@dataclass
class _State:
    conversation: Conversation = field(default_factory=Conversation)
    # One turn at a time per browser, so a double click cannot run a write twice at once.
    lock: threading.Lock = field(default_factory=threading.Lock)


def _json(value: Any) -> str:
    return escape(json.dumps(value, indent=2, ensure_ascii=False))


def _called(call: CalledTool) -> str:
    outcome = call.outcome
    status = "error" if outcome.is_error else "ok"
    if not call.answered:
        status = "no answer"
    confirmed = " · after your Confirm" if call.confirmed else ""
    result = (
        _json(outcome.structured)
        if outcome.structured is not None and not outcome.is_error
        else escape(outcome.text)
    )
    return (
        f"<li><strong>{escape(outcome.name)}</strong>: {status}{confirmed}"
        f"<pre>{_json(outcome.arguments)}</pre>"
        f"<details open><summary>Result</summary><pre>{result}</pre></details></li>"
    )


def _skipped(skipped: SkippedTool) -> str:
    return (
        f"<li><strong>{escape(skipped.name)}</strong>: {escape(skipped.reason)}"
        f"<pre>{_json(skipped.arguments)}</pre></li>"
    )


def _turn(turn: Turn) -> str:
    calls = (
        f"<ol>{''.join(_called(call) for call in turn.calls)}</ol>"
        if turn.calls
        else "<p>No tool was called.</p>"
    )
    skipped = (
        "<p>Asked for but not run:</p>"
        f"<ul>{''.join(_skipped(item) for item in turn.skipped)}</ul>"
        if turn.skipped
        else ""
    )
    reply = (
        "<h3>Model reply</h3>"
        "<p class='muted'>The model's words. Check them against the tool results.</p>"
        f"<pre>{escape(turn.reply)}</pre>"
        if turn.reply
        else ""
    )
    notice = f"<p class='warn'>{escape(turn.notice)}</p>" if turn.notice else ""
    return (
        "<section class='turn'>"
        f"<p><strong>You</strong></p><pre>{escape(turn.user_text)}</pre>"
        "<h3>Tools called</h3>"
        "<p class='muted'>Listed by the app from what the MCP server returned, or that it gave "
        "no answer. Not by the model.</p>"
        f"{calls}{skipped}{reply}{notice}</section>"
    )


def _button_form(action: str, label: str, token: str, proposal_id: str = "") -> str:
    proposal = (
        f"<input type='hidden' name='proposal_id' value='{escape(proposal_id)}'>"
        if proposal_id
        else ""
    )
    return (
        f"<form class='inline' method='post' action='{action}'>"
        f"<input type='hidden' name='csrf_token' value='{escape(token)}'>{proposal}"
        f"<button type='submit'>{label}</button></form>"
    )


def _pending(pending: PendingCall, token: str) -> str:
    rows = "".join(
        f"<tr><th>{escape(visible(name))}</th><td><pre>{escape(visible(value))}</pre></td></tr>"
        for name, value in pending.arguments.items()
    )
    return (
        "<section class='warn'><h2>Confirm this write</h2>"
        f"<p>The model asks to call <strong>{escape(pending.name)}</strong>. It has not run. "
        "Read every value: the model chose them, except the idempotency key, which the app made.</p>"
        f"<table>{rows}</table>"
        f"{_button_form('/chat/confirm', 'Confirm', token, pending.id)}"
        f"{_button_form('/chat/cancel', 'Cancel', token, pending.id)}"
        "</section>"
    )


def render_chat(
    screen: ChatScreen, conversation: Conversation, token: str, message: str = ""
) -> str:
    commands = ""
    if screen.commands:
        items = "".join(f"<li><code>{escape(command)}</code></li>" for command in screen.commands)
        commands = f"<p>The fake model knows these commands:</p><ul>{items}</ul>"
    withheld = (
        ""
        if screen.offers_profile
        else "<p>This model is not offered the profile tool. Start with --share-profile to offer it.</p>"
    )
    flash = f"<p class='warn'>{escape(message)}</p>" if message else ""
    pending = "" if conversation.pending is None else _pending(conversation.pending, token)
    body = (
        "<h1>Jobwatch chat</h1>"
        "<p><a href='/'>Review list</a></p>"
        f"<p class='muted'>Model: {escape(screen.model_name)}. Every tool is called over MCP. "
        "A read runs at once; a write waits for your Confirm. Nothing is sent to an employer, and "
        "no tool can mark an application as submitted.</p>"
        f"{commands}{withheld}"
        f"{''.join(_turn(turn) for turn in conversation.turns)}"
        f"{flash}{pending}"
        "<h2 id='end'>Message</h2>"
        "<form method='post' action='/chat'>"
        f"<input type='hidden' name='csrf_token' value='{escape(token)}'>"
        "<p><textarea name='message' rows='3' aria-label='Message'></textarea></p>"
        "<button type='submit'>Send</button></form>"
        f"<p>{_button_form('/chat/reset', 'Start over', token)}</p>"
    )
    return page("Jobwatch chat", body)


def add_chat_routes(
    app: FastAPI,
    sessions: Sessions,
    screen: ChatScreen,
    run_turn: RunChatTurn,
    confirm: ConfirmToolCall,
    cancel: CancelToolCall,
) -> None:
    """Add /chat to the review app. Call it before /mcp is mounted."""
    states: dict[str, _State] = {}

    def _state(session: Session) -> _State:
        return states.setdefault(session.id, _State())

    def _show(session: Session, state: _State, message: str = "", status: int = 200) -> Response:
        response = HTMLResponse(
            render_chat(screen, state.conversation, session.csrf_token, message),
            status_code=status,
        )
        response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
        return sessions.with_cookie(response, session)

    def _refused(request: Request, form: dict[str, str]) -> Response | None:
        if sessions.csrf_ok(request, form):
            return None
        return PlainTextResponse("CSRF token missing or invalid", status_code=403)

    @app.get("/chat", response_class=HTMLResponse)
    def show(request: Request) -> Response:
        session = sessions.open(request)
        state = _state(session)
        with state.lock:
            return _show(session, state)

    def _not_post() -> Response:
        return PlainTextResponse("this action takes a POST from the chat page", status_code=405)

    # Without these a GET would fall through to the MCP app mounted at the root.
    for path in ("/chat/confirm", "/chat/cancel", "/chat/reset"):
        app.add_api_route(path, _not_post, methods=["GET", "PUT", "PATCH", "DELETE"])

    @app.post("/chat")
    def send(request: Request, form: dict[str, str] = Depends(read_form)) -> Response:
        refused = _refused(request, form)
        if refused is not None:
            return refused
        session = sessions.open(request)
        state = _state(session)
        with state.lock:
            try:
                run_turn.execute(state.conversation, form.get("message", ""))
            except MessageRefused as exc:
                return _show(session, state, str(exc), status=409)
        return RedirectResponse(AFTER_POST, status_code=303)

    def _decide(request: Request, form: dict[str, str], action: Any) -> Response:
        refused = _refused(request, form)
        if refused is not None:
            return refused
        session = sessions.open(request)
        state = _state(session)
        with state.lock:
            try:
                action.execute(state.conversation, form.get("proposal_id", ""))
            except NothingWaiting as exc:
                return _show(session, state, str(exc), status=409)
        return RedirectResponse(AFTER_POST, status_code=303)

    @app.post("/chat/confirm")
    def confirm_write(request: Request, form: dict[str, str] = Depends(read_form)) -> Response:
        return _decide(request, form, confirm)

    @app.post("/chat/cancel")
    def cancel_write(request: Request, form: dict[str, str] = Depends(read_form)) -> Response:
        return _decide(request, form, cancel)

    @app.post("/chat/reset")
    def reset(request: Request, form: dict[str, str] = Depends(read_form)) -> Response:
        refused = _refused(request, form)
        if refused is not None:
            return refused
        session = sessions.open(request)
        state = _state(session)
        with state.lock:
            state.conversation = Conversation()
        return RedirectResponse("/chat", status_code=303)
