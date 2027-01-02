"""Layer: test.
Role: The LangGraph chat agent: state, checkpoint, interrupt, and the same safety rules as the loop.
Depends on: pytest, LangGraph, application, and adapters.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("langgraph")

from langgraph.checkpoint.memory import InMemorySaver

from jobwatch_intake.adapters.outbound.langgraph_chat import LangGraphChatAgent
from jobwatch_intake.adapters.outbound.mcp_tool_gateway import McpToolGateway
from jobwatch_intake.adapters.outbound.system_clock import SystemClock
from jobwatch_intake.application.chat import (
    CHAT_TOOLS,
    CancelToolCall,
    ConfirmToolCall,
    Conversation,
    MessageRefused,
    NothingWaiting,
    RunChatTurn,
    ToolGatewayError,
)
from jobwatch_intake.application.chat_checkpoint import about_to_confirm, from_state, to_state
from tests.chat_setup import (
    Browser,
    ListLog,
    ScriptedChatModel,
    asks,
    free_port,
    hidden,
    make_chat_web,
    running,
)
from tests.review_setup import make_server, save_example_job


class Gateway:
    """The real MCP server, which can be told to lose the answer of the next call."""

    def __init__(self, data_dir: Path):
        self._inner = McpToolGateway(make_server(data_dir))
        self.lose_next = False
        self.calls: list[str] = []

    def list_tools(self):
        return self._inner.list_tools()

    def call(self, name, arguments):
        self.calls.append(name)
        outcome = self._inner.call(name, arguments)
        if self.lose_next:
            self.lose_next = False
            raise ToolGatewayError("timed out")
        return outcome


def make_agent(gateway, *steps, saver=None) -> LangGraphChatAgent:
    log, clock = ListLog(), SystemClock()
    return LangGraphChatAgent(
        RunChatTurn(ScriptedChatModel(*steps), gateway, log, clock, CHAT_TOOLS),
        ConfirmToolCall(gateway, log, clock),
        CancelToolCall(),
        saver,
    )


def save_draft(job_id: str):
    return asks(("jobwatch_save_draft", {"job_id": job_id, "draft_text": "A draft."}))


def drafts(data_dir: Path) -> list[Path]:
    return list((data_dir / "drafts").glob("*-text.json"))


def paused(agent: LangGraphChatAgent, thread_id: str) -> tuple[str, ...]:
    return agent.graph.get_state({"configurable": {"thread_id": thread_id}}).next


@pytest.fixture
def world(tmp_path: Path):
    job_id = save_example_job(tmp_path)
    return tmp_path, job_id, Gateway(tmp_path)


def test_a_write_stops_the_graph_at_the_interrupt_until_confirm(world):
    data_dir, job_id, gateway = world
    saver = InMemorySaver()
    agent = make_agent(gateway, save_draft(job_id), saver=saver)
    conversation = Conversation()
    turn = agent.execute(conversation, "save it")
    assert turn.stopped_reason == "awaiting_confirmation"
    assert drafts(data_dir) == [] and gateway.calls == []
    (thread_id,) = saver.storage.keys()
    assert paused(agent, thread_id) == ("pause",)
    state = agent.graph.get_state({"configurable": {"thread_id": thread_id}}).values
    assert state["conversation"]["pending"]["name"] == "jobwatch_save_draft"
    # A checkpointer that writes to disk can store it as it is.
    json.dumps(state)

    turn = agent.confirm(conversation, conversation.pending.id)
    assert turn.notice == "Done after your Confirm."
    assert conversation.pending is None and len(drafts(data_dir)) == 1
    # The finished thread is dropped, with the chat text in it.
    assert list(saver.storage) == []


def test_cancel_writes_nothing(world):
    data_dir, job_id, gateway = world
    agent = make_agent(gateway, save_draft(job_id))
    conversation = Conversation()
    agent.execute(conversation, "save it")
    turn = agent.cancel(conversation, conversation.pending.id)
    assert turn.notice == "Cancelled. Nothing was written."
    assert gateway.calls == [] and drafts(data_dir) == []


def test_a_wrong_or_used_proposal_id_resumes_nothing(world):
    data_dir, job_id, gateway = world
    agent = make_agent(gateway, save_draft(job_id))
    conversation = Conversation()
    agent.execute(conversation, "save it")
    proposal = conversation.pending.id
    with pytest.raises(NothingWaiting):
        agent.confirm(conversation, "another")
    assert gateway.calls == []
    agent.confirm(conversation, proposal)
    with pytest.raises(NothingWaiting):
        agent.confirm(conversation, proposal)
    assert gateway.calls == ["jobwatch_save_draft"]


def test_a_new_message_is_refused_while_a_write_waits(world):
    _, job_id, gateway = world
    agent = make_agent(gateway, save_draft(job_id))
    conversation = Conversation()
    agent.execute(conversation, "save it")
    with pytest.raises(MessageRefused):
        agent.execute(conversation, "and another thing")
    assert conversation.pending is not None and len(conversation.turns) == 1


def test_a_second_agent_on_the_same_checkpointer_resumes_the_paused_turn(world):
    data_dir, job_id, gateway = world
    saver = InMemorySaver()
    first = make_agent(gateway, save_draft(job_id), saver=saver)
    conversation = Conversation()
    first.execute(conversation, "save it")
    second = make_agent(gateway, saver=saver)
    second.confirm(conversation, conversation.pending.id)
    assert len(drafts(data_dir)) == 1


def test_confirm_works_after_a_restart_lost_the_checkpoint(world):
    data_dir, job_id, gateway = world
    conversation = Conversation()
    make_agent(gateway, save_draft(job_id)).execute(conversation, "save it")
    key = conversation.pending.arguments["idempotency_key"]
    stored = to_state(about_to_confirm(conversation), "scripted", True)
    restored = from_state(json.loads(json.dumps(stored)), "scripted", True)

    turn = make_agent(gateway).confirm(restored, restored.pending.id)
    assert turn.notice == "Done after your Confirm."
    assert turn.calls[-1].outcome.arguments["idempotency_key"] == key
    assert len(drafts(data_dir)) == 1


def test_an_unanswered_confirm_pauses_again_and_can_be_sent_again(world):
    data_dir, job_id, gateway = world
    agent = make_agent(gateway, save_draft(job_id))
    conversation = Conversation()
    agent.execute(conversation, "save it")
    gateway.lose_next = True
    turn = agent.confirm(conversation, conversation.pending.id)
    assert "may or may not be written" in turn.notice
    assert conversation.pending.attempted
    turn = agent.confirm(conversation, conversation.pending.id)
    assert turn.notice == "Done after your Confirm."
    assert [call.answered for call in turn.calls] == [False, True]
    assert len(drafts(data_dir)) == 1


def test_forget_drops_paused_threads(world):
    _, job_id, gateway = world
    saver = InMemorySaver()
    agent = make_agent(gateway, save_draft(job_id), saver=saver)
    agent.execute(Conversation(), "save it")
    assert list(saver.storage)
    agent.forget()
    assert list(saver.storage) == []


@pytest.mark.parametrize("ending", ("confirm", "cancel"))
def test_the_chat_page_runs_on_the_graph(tmp_path: Path, ending):
    job_id = save_example_job(tmp_path)
    port = free_port()
    model = ScriptedChatModel(save_draft(job_id))
    app = make_chat_web(tmp_path, port, model, agent="langgraph")
    with running(app, port):
        browser = Browser(f"http://127.0.0.1:{port}")
        try:
            page = browser.send("save it")
            assert "Confirm this write" in page and drafts(tmp_path) == []
            proposal = hidden(page, "proposal_id")
            browser.post(f"/chat/{ending}", {"proposal_id": proposal})
            assert "Confirm this write" not in browser.page
            assert len(drafts(tmp_path)) == (1 if ending == "confirm" else 0)
            browser.post("/chat/reset", {})
            assert "save it" not in browser.open()
        finally:
            browser.close()
