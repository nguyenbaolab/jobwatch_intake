"""Layer: adapters.inbound.
Role: The chat screen. It shows which tools ran, from the results the app got, asks the person to
confirm every write, and renders all text as plain escaped text: no markdown, links, or images.
Depends on: the standard library, application, FastAPI, and web_common.

The handlers are plain functions, so a turn runs in a worker thread and can call back into /mcp of
the same server.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, ContextManager, Iterator, Sequence

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from jobwatch_intake.adapters.inbound.web_common import (
    CONTENT_SECURITY_POLICY,
    Session,
    Sessions,
    error_page,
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
from jobwatch_intake.application.chat_checkpoint import (
    CheckpointError,
    CheckpointStore,
    about_to_confirm,
    from_state,
    to_state,
)

# Where the browser lands after a post: at the newest turn and the message box.
AFTER_POST = "/chat#end"
NOT_SAVED = (
    "This conversation could not be saved, so a restart now would lose it or bring back an "
    "older one."
)
_log = logging.getLogger(__name__)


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
    return escape(visible(json.dumps(value, indent=2, ensure_ascii=False)))


def _called(call: CalledTool) -> str:
    outcome = call.outcome
    status = "error" if outcome.is_error else "ok"
    if not call.answered:
        status = "no answer"
    confirmed = " · after your Confirm" if call.confirmed else ""
    result = (
        _json(outcome.structured)
        if outcome.structured is not None and not outcome.is_error
        else escape(visible(outcome.text))
    )
    return (
        f"<li><strong>{escape(outcome.name)}</strong>: {status}{confirmed}"
        f"<pre>{_json(outcome.arguments)}</pre>"
        f"<details open><summary>Result</summary><pre>{result}</pre></details></li>"
    )


def _skipped(skipped: SkippedTool) -> str:
    return (
        f"<li><strong>{escape(visible(skipped.name))}</strong>: {escape(visible(skipped.reason))}"
        f"<pre>{_json(skipped.arguments)}</pre></li>"
    )


def _turn(turn: Turn, latest: bool = False) -> str:
    calls = (
        f"<ol class='calls'>{''.join(_called(call) for call in turn.calls)}</ol>"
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
        f"<pre>{escape(visible(turn.reply))}</pre>"
        if turn.reply
        else ""
    )
    notice = f"<p class='warn'>{escape(visible(turn.notice))}</p>" if turn.notice else ""
    anchor = " id='end'" if latest else ""
    return (
        f"<section class='turn'{anchor}>"
        f"<p><strong>You</strong></p><pre class='said'>{escape(visible(turn.user_text))}</pre>"
        "<h3>Tools called</h3>"
        "<p class='muted'>Listed by the app from what the MCP server returned, or that it gave "
        "no answer. Not by the model.</p>"
        f"{calls}{skipped}{reply}{notice}</section>"
    )


def _button_form(
    action: str, label: str, token: str, proposal_id: str = "", style: str = ""
) -> str:
    proposal = (
        f"<input type='hidden' name='proposal_id' value='{escape(proposal_id)}'>"
        if proposal_id
        else ""
    )
    return (
        f"<form class='{('inline ' + style).strip()}' method='post' action='{action}'>"
        f"<input type='hidden' name='csrf_token' value='{escape(token)}'>{proposal}"
        f"<button type='submit'>{label}</button></form>"
    )


def _thread_id(session_id: str) -> str:
    """The store keys a thread by a hash, so it holds no cookie value."""
    return hashlib.sha256(session_id.encode("utf-8")).hexdigest()


def _pending(pending: PendingCall, token: str) -> str:
    rows = "".join(
        f"<tr><th>{escape(visible(name))}</th><td><pre>{escape(visible(value))}</pre></td></tr>"
        for name, value in pending.arguments.items()
    )
    attempted = (
        "<p><strong>A Confirm was already sent and no answer was kept, so this may already be "
        "written.</strong> Confirm sends the same key, so it cannot be written twice.</p>"
        if pending.attempted
        else ""
    )
    return (
        "<section class='warn'><h2>Confirm this write</h2>"
        f"<p>The model asks to call <strong>{escape(pending.name)}</strong>. It has not run. "
        "Read every value: the model chose them, except the idempotency key, which the app made.</p>"
        f"{attempted}"
        f"<table class='kv stack'>{rows}</table>"
        f"{_button_form('/chat/confirm', 'Confirm', token, pending.id, 'primary')}"
        f"{_button_form('/chat/cancel', 'Cancel', token, pending.id)}"
        "</section>"
    )


def _notice(screen: ChatScreen) -> str:
    """Said before the first message: who is answering is not a person."""
    if screen.commands:
        return (
            "You are chatting with software, not a person. This demo uses a scripted stand-in "
            "for an AI model."
        )
    return "You are chatting with an AI system, not a person. Its replies can be wrong."


def render_chat(
    screen: ChatScreen, conversation: Conversation, token: str, message: str = ""
) -> str:
    commands = ""
    if screen.commands:
        items = "".join(f"<li><code>{escape(command)}</code></li>" for command in screen.commands)
        commands = f"<p>The fake model knows these commands:</p><ul class='commands'>{items}</ul>"
    withheld = (
        ""
        if screen.offers_profile
        else "<p>This model is not offered the profile tool. Start with --share-profile to offer it.</p>"
    )
    flash = f"<p class='warn'>{escape(message)}</p>" if message else ""
    pending = "" if conversation.pending is None else _pending(conversation.pending, token)
    count = len(conversation.turns)
    turns = "".join(
        _turn(turn, latest=index == count - 1) for index, turn in enumerate(conversation.turns)
    )
    # A post lands on the newest turn, so its results and any Confirm box are in view.
    anchor = "" if count else " id='end'"
    body = (
        "<h1>Jobwatch chat</h1>"
        f"<p class='warn'><strong>{escape(_notice(screen))}</strong></p>"
        f"<p class='muted'>Model: {escape(screen.model_name)}. Every tool is called over MCP. "
        "A read runs at once; a write waits for your Confirm. Nothing is sent to an employer, and "
        "no tool can mark an application as submitted.</p>"
        f"{commands}{withheld}"
        f"{turns}"
        f"{flash}{pending}"
        f"<section class='composer'><h2{anchor}>Message</h2>"
        "<form class='primary' method='post' action='/chat'>"
        f"<input type='hidden' name='csrf_token' value='{escape(token)}'>"
        "<p><textarea name='message' rows='3' aria-label='Message'></textarea></p>"
        "<button type='submit'>Send</button></form></section>"
        f"<p>{_button_form('/chat/reset', 'Start over', token)}</p>"
    )
    return page("Jobwatch chat", body, current="/chat")


def add_chat_routes(
    app: FastAPI,
    sessions: Sessions,
    screen: ChatScreen,
    run_turn: RunChatTurn,
    confirm: ConfirmToolCall,
    cancel: CancelToolCall,
    checkpoints: CheckpointStore | None = None,
    forget: Callable[[], None] | None = None,
) -> Callable[[], ContextManager[bool]]:
    """Add /chat to the review app. Call it before /mcp is mounted.

    forget drops what the chat runner itself keeps, when a conversation is reset or deleted.
    The returned context manager holds every chat still while user data is deleted, and forgets
    the conversations kept in memory. It yields False when a turn is running.
    """
    states: dict[str, _State] = {}

    def _state(session: Session) -> _State:
        if session.id in states:
            return states[session.id]
        state = _State()
        if checkpoints is not None:
            # Raises when the store cannot be read: an empty chat would overwrite the stored one.
            stored = checkpoints.load(_thread_id(session.id))
            if stored is not None:
                state.conversation = from_state(stored, screen.model_name, screen.offers_profile)
        return states.setdefault(session.id, state)

    def _known(session_id: str) -> bool:
        try:
            return checkpoints.load(_thread_id(session_id)) is not None
        except CheckpointError:
            # Keep the browser's id; the chat page reports the problem.
            return True

    if checkpoints is not None:
        sessions.known = _known

    def _save(session: Session, conversation: Conversation) -> bool:
        if checkpoints is None:
            return True
        try:
            checkpoints.save(
                _thread_id(session.id),
                to_state(conversation, screen.model_name, screen.offers_profile),
            )
        except CheckpointError as exc:
            _log.warning("checkpoint not saved: %s", exc)
            return False
        return True

    @app.exception_handler(CheckpointError)
    def _unavailable(request: Request, exc: CheckpointError) -> Response:
        return error_page(f"The chat cannot be opened: {exc}. Nothing was changed.", 503)

    def _show(session: Session, state: _State, message: str = "", status: int = 200) -> Response:
        response = HTMLResponse(
            render_chat(screen, state.conversation, session.csrf_token, message),
            status_code=status,
        )
        return sessions.with_cookie(response, session)

    def _refused(request: Request, form: dict[str, str]) -> Response | None:
        if sessions.csrf_ok(request, form):
            return None
        return error_page("CSRF token missing or invalid", 403)

    @app.get("/chat", response_class=HTMLResponse)
    def show(request: Request) -> Response:
        session = sessions.open(request)
        state = _state(session)
        with state.lock:
            return _show(session, state)

    @contextmanager
    def quiet() -> Iterator[bool]:
        held = []
        try:
            for state in list(states.values()):
                # Never wait: a running turn needs the event loop that would be waiting.
                if not state.lock.acquire(blocking=False):
                    yield False
                    return
                held.append(state)
            yield True
            for state in held:
                state.conversation = Conversation()
            if forget is not None:
                forget()
        finally:
            for state in held:
                state.lock.release()

    def _not_post() -> Response:
        return error_page("this action takes a POST from the chat page", 405)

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
            if not _save(session, state.conversation):
                return _show(session, state, NOT_SAVED)
        return RedirectResponse(AFTER_POST, status_code=303)

    def _decide(request: Request, form: dict[str, str], action: Any, writes: bool) -> Response:
        refused = _refused(request, form)
        if refused is not None:
            return refused
        session = sessions.open(request)
        state = _state(session)
        with state.lock:
            proposal_id = form.get("proposal_id", "")
            waiting = state.conversation.pending
            # Stored before the write runs; without that the write does not run.
            if writes and waiting is not None and waiting.id == proposal_id:
                if not _save(session, about_to_confirm(state.conversation)):
                    message = "The write did not run: the conversation could not be saved first."
                    return _show(session, state, message, status=503)
            try:
                action.execute(state.conversation, proposal_id)
            except NothingWaiting as exc:
                return _show(session, state, str(exc), status=409)
            if not _save(session, state.conversation):
                return _show(session, state, NOT_SAVED)
        return RedirectResponse(AFTER_POST, status_code=303)

    @app.post("/chat/confirm")
    def confirm_write(request: Request, form: dict[str, str] = Depends(read_form)) -> Response:
        return _decide(request, form, confirm, writes=True)

    @app.post("/chat/cancel")
    def cancel_write(request: Request, form: dict[str, str] = Depends(read_form)) -> Response:
        return _decide(request, form, cancel, writes=False)

    @app.post("/chat/reset")
    def reset(request: Request, form: dict[str, str] = Depends(read_form)) -> Response:
        refused = _refused(request, form)
        if refused is not None:
            return refused
        session = sessions.open(request)
        state = _state(session)
        with state.lock:
            if checkpoints is not None:
                checkpoints.delete(_thread_id(session.id))
            state.conversation = Conversation()
            if forget is not None:
                forget()
        return RedirectResponse("/chat", status_code=303)

    return quiet
