"""Layer: test.
Role: The chat turn: reads run, writes wait for the person, and the limits hold.
Depends on: application, with fake model and gateway.
"""

from dataclasses import replace

import pytest

from jobwatch_intake.adapters.outbound.system_clock import SystemClock
from jobwatch_intake.application.chat import (
    CHAT_TOOLS,
    CancelToolCall,
    ChatLimits,
    ChatReply,
    ConfirmToolCall,
    Conversation,
    MessageRefused,
    NothingWaiting,
    RunChatTurn,
    ToolGatewayError,
    ToolOutcome,
    ToolRequest,
    ToolSpec,
    TurnEvent,
)
from jobwatch_intake.application.llm import LlmError
from tests.chat_setup import ListLog, ScriptedChatModel, asks

SEARCH = ("jobwatch_search_jobs", {"query": "data"})
SAVE = ("jobwatch_save_draft", {"job_id": "job-0123456789ab", "draft_text": "Hi."})


def spec(name: str, read_only: bool) -> ToolSpec:
    properties = {"job_id": {"type": "string"}}
    required = ["job_id"]
    if not read_only:
        properties["idempotency_key"] = {"type": "string"}
        required.append("idempotency_key")
        properties["draft_text"] = {"type": "string"}
    schema = {"type": "object", "properties": properties, "required": required}
    return ToolSpec(name, name, schema, read_only)


class FakeGateway:
    def __init__(self, *failures: Exception, text: str = "found", tools=None):
        self.failures = list(failures)
        self.text = text
        self.calls: list[tuple[str, dict]] = []
        self.refuse = False
        self.tools = tools or [
            spec("jobwatch_search_jobs", True),
            spec("jobwatch_save_draft", False),
        ]

    def list_tools(self):
        return self.tools

    def call(self, name, arguments):
        self.calls.append((name, arguments))
        if self.failures:
            raise self.failures.pop(0)
        if self.refuse:
            return ToolOutcome(name, arguments, True, "Too many calls.")
        return ToolOutcome(name, arguments, False, self.text, {"ok": True})


def chat(model, gateway, allowed=CHAT_TOOLS, limits=ChatLimits(), **more):
    log = ListLog()
    run = RunChatTurn(model, gateway, log, SystemClock(), allowed, limits, **more)
    confirm = ConfirmToolCall(gateway, log, SystemClock(), limits)
    return run, confirm, log, Conversation()


def tool_messages(messages) -> list[str]:
    return [message.content for message in messages if message.role == "tool"]


def test_read_tool_runs_and_the_reply_follows():
    model = ScriptedChatModel(asks(SEARCH), ChatReply("One posting."))
    gateway = FakeGateway()
    run, _confirm, log, conversation = chat(model, gateway)
    turn = run.execute(conversation, "find data jobs")
    assert gateway.calls == [SEARCH]
    assert [call.outcome.name for call in turn.calls] == ["jobwatch_search_jobs"]
    assert (turn.reply, turn.stopped_reason, turn.notice) == ("One posting.", "answered", "")
    assert tool_messages(model.seen[1][0]) == ["found"]
    assert isinstance(log.events[-1], TurnEvent)
    assert (log.events[-1].model_calls, log.events[-1].tool_calls) == (2, 1)


def test_write_tool_waits_for_confirmation():
    model = ScriptedChatModel(asks(SAVE, SEARCH))
    gateway = FakeGateway()
    run, _confirm, _log, conversation = chat(model, gateway)
    turn = run.execute(conversation, "save it")
    assert gateway.calls == []
    assert turn.calls == []
    assert turn.stopped_reason == "awaiting_confirmation"
    assert conversation.pending.name == "jobwatch_save_draft"
    assert conversation.pending.arguments["draft_text"] == "Hi."
    # The request after the write is not run either.
    assert [item.name for item in turn.skipped] == ["jobwatch_search_jobs"]
    assert len(model.seen) == 1
    with pytest.raises(MessageRefused):
        run.execute(conversation, "and another thing")


def test_idempotency_key_comes_from_the_app_not_the_model():
    name, arguments = SAVE
    model = ScriptedChatModel(
        asks(("jobwatch_search_jobs", {"query": "x", "idempotency_key": "model"})),
        asks((name, {**arguments, "idempotency_key": "model-chosen"})),
    )
    gateway = FakeGateway()
    run, confirm, _log, conversation = chat(model, gateway)
    run.execute(conversation, "save it")
    assert gateway.calls == [("jobwatch_search_jobs", {"query": "x"})]
    key = conversation.pending.arguments["idempotency_key"]
    assert key.startswith("chat-") and key != "model-chosen"
    confirm.execute(conversation, conversation.pending.id)
    assert gateway.calls[-1] == (name, {**arguments, "idempotency_key": key})


def test_model_does_not_see_the_idempotency_key_parameter():
    model = ScriptedChatModel()
    gateway = FakeGateway()
    run, _confirm, _log, conversation = chat(model, gateway)
    run.execute(conversation, "hello")
    offered = {tool.name: tool.input_schema for tool in model.seen[0][1]}
    schema = offered["jobwatch_save_draft"]
    assert "idempotency_key" not in schema["properties"]
    assert schema["required"] == ["job_id"]
    # The server's own schema is not changed.
    assert "idempotency_key" in gateway.tools[1].input_schema["properties"]


def test_confirming_twice_writes_once():
    model = ScriptedChatModel(asks(SAVE), ChatReply("ok"))
    gateway = FakeGateway()
    run, confirm, log, conversation = chat(model, gateway)
    run.execute(conversation, "save it")
    proposal = conversation.pending.id
    turn = confirm.execute(conversation, proposal)
    with pytest.raises(NothingWaiting):
        confirm.execute(conversation, proposal)
    assert len(gateway.calls) == 1
    assert [call.confirmed for call in turn.calls] == [True]
    assert turn.notice == "Done after your Confirm."
    assert [event.confirmed for event in log.events if hasattr(event, "tool")] == [True]
    # The next turn's model sees what really happened.
    run.execute(conversation, "thanks")
    assert tool_messages(model.seen[-1][0]) == ["found"]
    assert len(model.seen) == 2


def test_cancel_writes_nothing():
    model = ScriptedChatModel(asks(SAVE))
    gateway = FakeGateway()
    run, confirm, _log, conversation = chat(model, gateway)
    run.execute(conversation, "save it")
    proposal = conversation.pending.id
    with pytest.raises(NothingWaiting):
        CancelToolCall().execute(conversation, "another-proposal")
    turn = CancelToolCall().execute(conversation, proposal)
    with pytest.raises(NothingWaiting):
        confirm.execute(conversation, proposal)
    assert gateway.calls == []
    assert turn.notice == "Cancelled. Nothing was written."
    assert tool_messages(conversation.history[-1]) == [turn.notice]


def test_transport_error_on_confirm_keeps_the_same_key():
    model = ScriptedChatModel(asks(SAVE))
    gateway = FakeGateway(ToolGatewayError("timed out"))
    run, confirm, _log, conversation = chat(model, gateway)
    run.execute(conversation, "save it")
    proposal = conversation.pending.id
    turn = confirm.execute(conversation, proposal)
    assert conversation.pending.id == proposal and conversation.pending.attempted
    assert "may or may not be written" in turn.notice
    confirm.execute(conversation, proposal)
    assert conversation.pending is None
    assert gateway.calls[0] == gateway.calls[1]


def test_tool_call_limit_stops_the_turn():
    model = ScriptedChatModel(asks(*[SEARCH] * 4), asks(*[SEARCH] * 3))
    gateway = FakeGateway()
    run, _confirm, _log, conversation = chat(model, gateway)
    turn = run.execute(conversation, "search a lot")
    assert turn.stopped_reason == "tool_call_limit"
    # Four ran; none of the batch that would pass six ran.
    assert len(gateway.calls) == 4
    assert len(turn.skipped) == 3


def test_model_call_limit_stops_the_turn():
    model = ScriptedChatModel(*[asks(SEARCH) for _ in range(9)])
    gateway = FakeGateway()
    run, _confirm, _log, conversation = chat(model, gateway)
    turn = run.execute(conversation, "loop")
    assert turn.stopped_reason == "model_call_limit"
    assert len(model.seen) == 5 and len(gateway.calls) == 5


def test_turn_deadline_stops_the_turn():
    now = [0.0]

    def slow(_messages):
        now[0] += 100
        return asks(SEARCH)

    model = ScriptedChatModel(slow)
    gateway = FakeGateway()
    run, _confirm, _log, conversation = chat(model, gateway, timer=lambda: now[0])
    turn = run.execute(conversation, "search")
    assert turn.stopped_reason == "deadline"
    assert gateway.calls == []
    assert [item.reason for item in turn.skipped] == ["the turn took too long"]


def test_unknown_tool_is_reported_not_run():
    model = ScriptedChatModel(
        asks(("delete_everything", {}), ("jobwatch_save_draft", {})), ChatReply("sorry")
    )
    gateway = FakeGateway()
    # The server lists save_draft, but the chat was not allowed to offer it.
    run, _confirm, _log, conversation = chat(model, gateway, frozenset({"jobwatch_search_jobs"}))
    turn = run.execute(conversation, "delete it all")
    assert gateway.calls == []
    assert conversation.pending is None
    assert [item.name for item in turn.skipped] == ["delete_everything", "jobwatch_save_draft"]
    assert turn.stopped_reason == "answered"
    assert [tool.name for tool in model.seen[0][1]] == ["jobwatch_search_jobs"]


def test_model_error_ends_the_turn_with_a_message():
    model = ScriptedChatModel(asks(SEARCH), LlmError("no server"))
    gateway = FakeGateway()
    run, _confirm, log, conversation = chat(model, gateway)
    turn = run.execute(conversation, "search")
    assert turn.stopped_reason == "model_error"
    assert "no server" in turn.notice
    assert len(turn.calls) == 1
    failed = [event for event in log.events if getattr(event, "ok", None) is False]
    assert [event.error_type for event in failed] == ["LlmError"]
    assert conversation.history[-1][-1].role == "assistant"


def test_long_tool_result_is_cut_before_the_model_sees_it():
    model = ScriptedChatModel(asks(SEARCH))
    gateway = FakeGateway(text="x" * 9000)
    run, _confirm, _log, conversation = chat(model, gateway)
    turn = run.execute(conversation, "search")
    seen = tool_messages(model.seen[1][0])[0]
    assert seen.startswith("x" * 6000 + "\n[cut")
    assert len(seen) < 6100
    # The person still gets the whole result.
    assert len(turn.calls[0].outcome.text) == 9000


def test_history_is_trimmed_at_turn_boundaries():
    model = ScriptedChatModel(*[step for _ in range(8) for step in (asks(SEARCH), ChatReply("ok"))])
    run, _confirm, _log, conversation = chat(model, FakeGateway())
    for number in range(8):
        run.execute(conversation, f"turn {number}")
    assert len(conversation.history) == 6
    assert [turn[0].content for turn in conversation.history] == [f"turn {n}" for n in range(2, 8)]
    context = model.seen[-2][0]
    assert (context[0].role, context[0].content) == ("user", "turn 1")
    assert len([message for message in context if message.role == "user"]) == 7


def test_empty_and_too_long_messages_start_no_turn():
    model = ScriptedChatModel()
    run, _confirm, _log, conversation = chat(model, FakeGateway())
    for text in ("   ", "a" * 4001):
        with pytest.raises(MessageRefused):
            run.execute(conversation, text)
    assert model.seen == [] and conversation.turns == []


def test_a_repeated_call_id_does_not_overwrite_an_earlier_result():
    read = ToolRequest("call_0", *SEARCH)
    write = ToolRequest("call_0", *SAVE)
    model = ScriptedChatModel(ChatReply("", (read,)), ChatReply("", (write,)))
    run, confirm, _log, conversation = chat(model, FakeGateway())
    run.execute(conversation, "search, then save")
    confirm.execute(conversation, conversation.pending.id)
    assert tool_messages(conversation.history[-1]) == ["found", "found"]


def test_no_answer_is_listed_and_a_later_refusal_does_not_claim_nothing_was_written():
    model = ScriptedChatModel(asks(SAVE), ChatReply("ok"))
    gateway = FakeGateway(ToolGatewayError("timed out"))
    run, confirm, _log, conversation = chat(model, gateway)
    run.execute(conversation, "save it")
    proposal = conversation.pending.id
    turn = confirm.execute(conversation, proposal)
    assert [(call.confirmed, call.answered) for call in turn.calls] == [(True, False)]

    gateway.refuse = True
    turn = confirm.execute(conversation, proposal)
    assert conversation.pending is None
    assert [call.answered for call in turn.calls] == [False, True]
    assert "Nothing was written" not in turn.notice
    assert "may already be written" in turn.notice
    # The model is told the same thing as the person.
    assert "may already be written" in tool_messages(conversation.history[-1])[0]


def test_a_first_refusal_still_says_nothing_was_written():
    model = ScriptedChatModel(asks(SAVE))
    gateway = FakeGateway()
    gateway.refuse = True
    run, confirm, _log, conversation = chat(model, gateway)
    run.execute(conversation, "save it")
    turn = confirm.execute(conversation, conversation.pending.id)
    assert turn.notice == "Refused by the tool. Nothing was written."


@pytest.mark.parametrize(
    "arguments",
    [
        {"job_id": 7},
        {"job_id": "job-0123456789ab", "status": "submitted"},
        {},
    ],
)
def test_a_waiting_write_that_does_not_fit_the_schema_is_not_sent(arguments):
    """What a restored conversation holds could have been changed in the database."""
    model = ScriptedChatModel(asks(SAVE))
    gateway = FakeGateway()
    run, confirm, _log, conversation = chat(model, gateway)
    run.execute(conversation, "save it")
    pending = replace(
        conversation.pending,
        arguments={**arguments, "idempotency_key": "chat-1"} if arguments else {},
    )
    conversation.pending = pending
    turn = confirm.execute(conversation, pending.id)
    assert gateway.calls == [] and conversation.pending is None
    assert turn.notice.startswith("Not run:") and "Nothing was written" in turn.notice
    assert conversation.history[-1][-1].content == f"[{turn.notice}]"


def test_each_proposed_write_gets_its_own_idempotency_key():
    model = ScriptedChatModel(asks(SAVE), asks(SAVE))
    gateway = FakeGateway()
    run, confirm, _log, conversation = chat(model, gateway)
    keys = []
    for _ in range(2):
        run.execute(conversation, "save it")
        keys.append(conversation.pending.arguments["idempotency_key"])
        confirm.execute(conversation, conversation.pending.id)
    assert keys[0] != keys[1]
