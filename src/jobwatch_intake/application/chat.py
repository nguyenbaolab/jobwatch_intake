"""Layer: application.
Role: One chat turn over tools. A model asks for tools, the app runs the read-only ones through a
tool gateway, and holds every write until a person confirms it. The limits are enforced here, and
the record of which tools ran is made from the gateway's results, never from the model's words.
Depends on: the standard library and application.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Callable, Protocol, Sequence

from jobwatch_intake.application.llm import LlmError
from jobwatch_intake.application.ports import Clock
from jobwatch_intake.application.tool_arguments import argument_problem

PROFILE_TOOL = "jobwatch_get_profile"
# The chat offers a tool only when it is named here, whatever the server lists.
CHAT_TOOLS = frozenset(
    {
        "jobwatch_search_jobs",
        "jobwatch_get_job",
        PROFILE_TOOL,
        "jobwatch_save_draft",
        "jobwatch_update_application",
    }
)
# The only tools that may run without the person. The server must mark them read-only as well.
READ_TOOLS = frozenset({"jobwatch_search_jobs", "jobwatch_get_job", PROFILE_TOOL})
# Made by the app for each proposed write. The model is never shown this parameter.
KEY_PARAMETER = "idempotency_key"
SHOWN_TURNS = 30
# The history entry of a proposed write until the person decides.
_WAITING = "Not run yet: waiting for the person to press Confirm."


def allowed_tools(model_is_external: bool, share_profile: bool) -> frozenset[str]:
    """An external model does not get the profile unless the person asked for that."""
    if model_is_external and not share_profile:
        return CHAT_TOOLS - {PROFILE_TOOL}
    return CHAT_TOOLS


@dataclass(frozen=True)
class ToolRequest:
    """A tool the model asks for. Asking runs nothing."""

    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ChatMessage:
    role: str  # user, assistant, or tool
    content: str = ""
    tool_requests: tuple[ToolRequest, ...] = ()
    tool_call_id: str = ""


@dataclass(frozen=True)
class ChatReply:
    text: str
    tool_requests: tuple[ToolRequest, ...] = ()
    model: str = ""
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]
    read_only: bool


@dataclass(frozen=True)
class ToolOutcome:
    name: str
    arguments: dict[str, Any]
    is_error: bool
    text: str
    structured: dict[str, Any] | None = None


class ToolGatewayError(Exception):
    """The tool server could not be reached or gave no answer, so the outcome is unknown."""


class ChatModel(Protocol):
    name: str

    def reply(self, messages: Sequence[ChatMessage], tools: Sequence[ToolSpec]) -> ChatReply:
        """The next reply of the conversation, or raise LlmError."""


class ToolGateway(Protocol):
    def list_tools(self) -> Sequence[ToolSpec]:
        """The tools the server offers. Raise ToolGatewayError when it cannot be asked."""

    def call(self, name: str, arguments: dict[str, Any]) -> ToolOutcome:
        """Run one tool. A refusal is an outcome with is_error; no answer is ToolGatewayError."""


@dataclass(frozen=True)
class ModelEvent:
    at: datetime
    turn_id: str
    model: str
    seconds: float
    prompt_tokens: int | None
    completion_tokens: int | None
    ok: bool
    error_type: str | None = None


@dataclass(frozen=True)
class ToolEvent:
    at: datetime
    turn_id: str
    tool: str
    seconds: float
    is_error: bool
    confirmed: bool
    result_chars: int


@dataclass(frozen=True)
class TurnEvent:
    at: datetime
    turn_id: str
    model_calls: int
    tool_calls: int
    seconds: float
    stopped_reason: str


class ChatLog(Protocol):
    def record(self, event: ModelEvent | ToolEvent | TurnEvent) -> None:
        """Keep numbers about one step. Events carry no message text, arguments, or results."""


@dataclass(frozen=True)
class ChatLimits:
    """First guesses, not tuned from measurements."""

    model_calls: int = 5
    tool_calls: int = 6
    turn_seconds: float = 90.0
    result_chars: int = 6000
    message_chars: int = 4000
    history_turns: int = 6


@dataclass(frozen=True)
class CalledTool:
    outcome: ToolOutcome
    # True when the person pressed Confirm for it.
    confirmed: bool = False
    # False when no answer came back, so what the tool did is unknown.
    answered: bool = True


@dataclass(frozen=True)
class SkippedTool:
    name: str
    arguments: dict[str, Any]
    reason: str


@dataclass
class Turn:
    id: str
    user_text: str
    calls: list[CalledTool] = field(default_factory=list)
    skipped: list[SkippedTool] = field(default_factory=list)
    reply: str = ""
    notice: str = ""
    stopped_reason: str = ""


@dataclass(frozen=True)
class PendingCall:
    """A write the model asked for. It runs only when the person confirms this id."""

    id: str
    turn_id: str
    tool_call_id: str
    name: str
    arguments: dict[str, Any]
    # A Confirm was sent and no answer came back.
    attempted: bool = False


@dataclass
class Conversation:
    turns: list[Turn] = field(default_factory=list)
    # One list per past turn, so trimming never cuts a turn in half.
    history: list[list[ChatMessage]] = field(default_factory=list)
    pending: PendingCall | None = None


class MessageRefused(Exception):
    """The message starts no turn: it is empty, too long, or a write is still waiting."""


class NothingWaiting(Exception):
    """The proposal being confirmed or cancelled is not the one waiting now."""


def _new_id() -> str:
    return uuid.uuid4().hex


def _without_key(spec: ToolSpec) -> ToolSpec:
    schema = dict(spec.input_schema)
    schema["properties"] = {
        name: value
        for name, value in schema.get("properties", {}).items()
        if name != KEY_PARAMETER
    }
    if "required" in schema:
        schema["required"] = [name for name in schema["required"] if name != KEY_PARAMETER]
    return replace(spec, input_schema=schema)


def _no_answer(name: str, arguments: dict[str, Any], error: Exception) -> ToolOutcome:
    return ToolOutcome(name, arguments, True, f"The MCP call got no answer: {error}.")


def _for_model(outcome: ToolOutcome, limit: int) -> str:
    text = ("error: " if outcome.is_error else "") + outcome.text
    if len(text) <= limit:
        return text
    return text[:limit] + "\n[cut: the result is longer]"


class _ToolRunner:
    """Call one tool through the gateway and log how long it took."""

    def __init__(
        self,
        gateway: ToolGateway,
        log: ChatLog,
        clock: Clock,
        timer: Callable[[], float],
    ):
        self.gateway = gateway
        self.log = log
        self.clock = clock
        self.timer = timer

    def call(
        self, name: str, arguments: dict[str, Any], turn_id: str, confirmed: bool
    ) -> ToolOutcome:
        started = self.timer()
        outcome: ToolOutcome | None = None
        try:
            outcome = self.gateway.call(name, dict(arguments))
            return outcome
        finally:
            self.log.record(
                ToolEvent(
                    at=self.clock.now(),
                    turn_id=turn_id,
                    tool=name,
                    seconds=self.timer() - started,
                    is_error=outcome is None or outcome.is_error,
                    confirmed=confirmed,
                    result_chars=0 if outcome is None else len(outcome.text),
                )
            )


class RunChatTurn:
    def __init__(
        self,
        model: ChatModel,
        gateway: ToolGateway,
        log: ChatLog,
        clock: Clock,
        allowed: frozenset[str],
        limits: ChatLimits = ChatLimits(),
        timer: Callable[[], float] = time.monotonic,
        new_id: Callable[[], str] = _new_id,
    ):
        self._model = model
        self._tools = _ToolRunner(gateway, log, clock, timer)
        self._log = log
        self._clock = clock
        self._allowed = allowed
        self._limits = limits
        self._timer = timer
        self._new_id = new_id

    def execute(self, conversation: Conversation, text: str) -> Turn:
        text = text.strip()
        if not text:
            raise MessageRefused("The message is empty.")
        if len(text) > self._limits.message_chars:
            raise MessageRefused(
                f"The message is longer than {self._limits.message_chars} characters."
            )
        if conversation.pending is not None:
            raise MessageRefused("Confirm or cancel the waiting write first.")

        turn = Turn(id=self._new_id(), user_text=text)
        messages = [ChatMessage("user", text)]
        started = self._timer()
        model_calls, tool_calls = self._loop(conversation, turn, messages, started)

        if turn.stopped_reason != "answered":
            # History always ends with the assistant, so the next message follows cleanly.
            messages.append(ChatMessage("assistant", f"[{turn.notice}]"))
        conversation.history.append(messages)
        del conversation.history[: -self._limits.history_turns]
        conversation.turns.append(turn)
        del conversation.turns[:-SHOWN_TURNS]
        self._log.record(
            TurnEvent(
                at=self._clock.now(),
                turn_id=turn.id,
                model_calls=model_calls,
                tool_calls=tool_calls,
                seconds=self._timer() - started,
                stopped_reason=turn.stopped_reason,
            )
        )
        return turn

    def _loop(
        self,
        conversation: Conversation,
        turn: Turn,
        messages: list[ChatMessage],
        started: float,
    ) -> tuple[int, int]:
        """Run the turn until it stops. Return how many model calls and tool requests it used."""
        limits = self._limits
        model_calls = 0
        tool_calls = 0

        def stop(reason: str, notice: str) -> tuple[int, int]:
            turn.stopped_reason = reason
            turn.notice = notice
            return model_calls, tool_calls

        def late() -> bool:
            return self._timer() - started >= limits.turn_seconds

        def skip(request: ToolRequest, reason: str) -> None:
            turn.skipped.append(SkippedTool(request.name, dict(request.arguments), reason))
            messages.append(
                ChatMessage("tool", f"Not run: {reason}.", tool_call_id=request.id)
            )

        too_slow = f"Turn stopped: it took longer than {limits.turn_seconds:g} seconds."
        try:
            listed = self._tools.gateway.list_tools()
        except ToolGatewayError as exc:
            return stop("gateway_error", f"The MCP server could not be reached: {exc}.")
        offered = {spec.name: spec for spec in listed if spec.name in self._allowed}
        shown_to_model = tuple(_without_key(spec) for spec in offered.values())

        while True:
            if model_calls >= limits.model_calls:
                return stop(
                    "model_call_limit",
                    f"Turn stopped: the model was called {limits.model_calls} times.",
                )
            if late():
                return stop("deadline", too_slow)
            past = [message for earlier in conversation.history for message in earlier]
            model_calls += 1
            try:
                reply = self._ask(turn.id, past + messages, shown_to_model)
            except LlmError as exc:
                return stop("model_error", f"The model could not answer: {exc}")
            turn.reply = reply.text
            messages.append(ChatMessage("assistant", reply.text, reply.tool_requests))
            requests = reply.tool_requests
            if not requests:
                return stop("answered", "")

            # The whole batch is checked before any of it runs.
            if tool_calls + len(requests) > limits.tool_calls:
                for request in requests:
                    skip(request, "over the tool call limit")
                return stop(
                    "tool_call_limit",
                    f"Turn stopped: more than {limits.tool_calls} tool calls were asked for. "
                    "None of the last batch ran.",
                )
            tool_calls += len(requests)

            for index, request in enumerate(requests):
                spec = offered.get(request.name)
                if spec is None:
                    skip(request, "there is no tool with that name")
                    continue
                if late():
                    for rest in requests[index:]:
                        skip(rest, "the turn took too long")
                    return stop("deadline", too_slow)
                arguments = {
                    name: value
                    for name, value in request.arguments.items()
                    if name != KEY_PARAMETER
                }
                # Fail closed: a server that marks a write as read-only cannot make it run.
                if spec.name not in READ_TOOLS or spec.read_only is not True:
                    arguments[KEY_PARAMETER] = f"chat-{self._new_id()}"
                    conversation.pending = PendingCall(
                        id=self._new_id(),
                        turn_id=turn.id,
                        tool_call_id=request.id,
                        name=spec.name,
                        arguments=arguments,
                    )
                    messages.append(ChatMessage("tool", _WAITING, tool_call_id=request.id))
                    for rest in requests[index + 1 :]:
                        skip(rest, "a write is waiting for confirmation")
                    return stop(
                        "awaiting_confirmation",
                        "A write is waiting for Confirm. Nothing was written yet.",
                    )
                answered = True
                try:
                    outcome = self._tools.call(spec.name, arguments, turn.id, confirmed=False)
                except ToolGatewayError as exc:
                    answered = False
                    outcome = _no_answer(spec.name, arguments, exc)
                turn.calls.append(CalledTool(outcome, answered=answered))
                messages.append(
                    ChatMessage(
                        "tool",
                        _for_model(outcome, limits.result_chars),
                        tool_call_id=request.id,
                    )
                )

    def _ask(
        self, turn_id: str, messages: Sequence[ChatMessage], tools: Sequence[ToolSpec]
    ) -> ChatReply:
        started = self._timer()
        reply: ChatReply | None = None
        error_type: str | None = None
        try:
            reply = self._model.reply(messages, tools)
            return reply
        except Exception as exc:
            error_type = type(exc).__name__
            raise
        finally:
            self._log.record(
                ModelEvent(
                    at=self._clock.now(),
                    turn_id=turn_id,
                    model=(reply.model if reply else "") or self._model.name,
                    seconds=self._timer() - started,
                    prompt_tokens=reply.prompt_tokens if reply else None,
                    completion_tokens=reply.completion_tokens if reply else None,
                    ok=reply is not None,
                    error_type=error_type,
                )
            )


def _waiting(conversation: Conversation, proposal_id: str) -> PendingCall:
    pending = conversation.pending
    if pending is None or pending.id != proposal_id:
        raise NothingWaiting("That proposal is not waiting any more. Nothing new was written.")
    return pending


def _settle(conversation: Conversation, pending: PendingCall, result: str, closing: str) -> None:
    """Put what happened to the waiting write into the history of its turn, the latest one."""
    messages = conversation.history[-1]
    # Matched by content too: some servers use the same call id again within a turn.
    for index, message in enumerate(messages):
        if message.content == _WAITING and message.tool_call_id == pending.tool_call_id:
            messages[index] = replace(message, content=result)
    messages[-1] = ChatMessage("assistant", f"[{closing}]")


class ConfirmToolCall:
    """Run the waiting write exactly as it was shown, with the key made when it was proposed."""

    def __init__(
        self,
        gateway: ToolGateway,
        log: ChatLog,
        clock: Clock,
        limits: ChatLimits = ChatLimits(),
        timer: Callable[[], float] = time.monotonic,
    ):
        self._tools = _ToolRunner(gateway, log, clock, timer)
        self._limits = limits

    def execute(self, conversation: Conversation, proposal_id: str) -> Turn:
        pending = _waiting(conversation, proposal_id)
        turn = conversation.turns[-1]
        # The waiting write may come from a stored conversation, so it is checked again here.
        try:
            problem = self._problem(pending)
        except ToolGatewayError as exc:
            turn.notice = (
                f"No answer from the MCP server ({exc}), so the write could not be checked and "
                "was not sent. Press Confirm again."
            )
            return turn
        if problem:
            return _refuse(conversation, turn, pending, problem)
        try:
            outcome = self._tools.call(
                pending.name, pending.arguments, pending.turn_id, confirmed=True
            )
        except ToolGatewayError as exc:
            conversation.pending = replace(pending, attempted=True)
            turn.calls.append(
                CalledTool(
                    _no_answer(pending.name, dict(pending.arguments), exc),
                    confirmed=True,
                    answered=False,
                )
            )
            turn.notice = (
                f"No answer from the MCP server ({exc}), so it may or may not be written. "
                "Press Confirm again: it sends the same key, so it cannot be written twice."
            )
            return turn
        conversation.pending = None
        turn.calls.append(CalledTool(outcome, confirmed=True))
        result = _for_model(outcome, self._limits.result_chars)
        if not outcome.is_error:
            turn.notice = "Done after your Confirm."
        elif pending.attempted:
            # This refusal says nothing about what the unanswered call did.
            turn.notice = (
                "Refused by the tool this time. An earlier Confirm got no answer, so it may "
                "already be written; check the review page."
            )
            result = f"{result}\n[{turn.notice}]"
        else:
            turn.notice = "Refused by the tool. Nothing was written."
        _settle(conversation, pending, result, turn.notice)
        return turn

    def _problem(self, pending: PendingCall) -> str:
        """Why the arguments do not fit the schema the server lists now; "" when they do."""
        specs = {spec.name: spec for spec in self._tools.gateway.list_tools()}
        spec = specs.get(pending.name)
        if spec is None:
            return "the server has no tool with that name"
        return argument_problem(spec.input_schema, pending.arguments)


def _refuse(conversation: Conversation, turn: Turn, pending: PendingCall, problem: str) -> Turn:
    conversation.pending = None
    turn.notice = f"Not run: {problem}." + (
        " An earlier Confirm got no answer, so it may already be written; check the review page."
        if pending.attempted
        else " Nothing was written."
    )
    _settle(conversation, pending, turn.notice, turn.notice)
    return turn


class CancelToolCall:
    def execute(self, conversation: Conversation, proposal_id: str) -> Turn:
        pending = _waiting(conversation, proposal_id)
        turn = conversation.turns[-1]
        conversation.pending = None
        turn.notice = (
            "Cancelled. An earlier Confirm got no answer, so it may already be written; "
            "check the review page."
            if pending.attempted
            else "Cancelled. Nothing was written."
        )
        _settle(conversation, pending, turn.notice, turn.notice)
        return turn
