"""Layer: adapters.outbound.
Role: The chat agent as a LangGraph graph. The graph decides only the order: it keeps the turn in
its state, and stops with interrupt() while a write waits for the person. Every rule (which tools
are offered, the limits, what runs without Confirm, what Confirm sends) is a step of
application.chat, the same code the plain loop runs.

    open -> model <-> tools -> finish -> (a write waits) pause -> END
                                          ^ interrupt() here, resumed by confirm or cancel

The app's Conversation stays the record that is shown and stored. A checkpoint holds one paused
turn; when it is gone (a restart with the in-memory saver) it is rebuilt from the Conversation.
Depends on: the standard library, LangGraph, and application.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict
from typing import Any, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from langsmith import tracing_context

from jobwatch_intake.application.chat import (
    CancelToolCall,
    ConfirmToolCall,
    Conversation,
    RunChatTurn,
    ToolRequest,
    ToolSpec,
    Turn,
    TurnWork,
    waiting_call,
)
from jobwatch_intake.application.chat_checkpoint import (
    conversation_from_data,
    message_from_data,
    turn_from_data,
)


class GraphState(TypedDict, total=False):
    # Plain data only, so any LangGraph checkpointer can store it.
    text: str
    conversation: dict[str, Any]
    work: dict[str, Any]


def _thread_data(conversation: Conversation) -> dict[str, Any]:
    return {
        "turns": [asdict(turn) for turn in conversation.turns],
        "history": [[asdict(message) for message in turn] for turn in conversation.history],
        "pending": None if conversation.pending is None else asdict(conversation.pending),
    }


def _work(data: dict[str, Any]) -> TurnWork:
    return TurnWork(
        turn=turn_from_data(data["turn"]),
        messages=[message_from_data(item) for item in data["messages"]],
        started=data["started"],
        offered={name: ToolSpec(**spec) for name, spec in data["offered"].items()},
        model_calls=data["model_calls"],
        tool_calls=data["tool_calls"],
        requests=tuple(ToolRequest(**item) for item in data["requests"]),
    )


def _state(conversation: Conversation, work: TurnWork) -> GraphState:
    return {"conversation": _thread_data(conversation), "work": asdict(work)}


def _config(thread_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": thread_id}}


class LangGraphChatAgent:
    def __init__(
        self,
        run: RunChatTurn,
        confirm: ConfirmToolCall | None = None,
        cancel: CancelToolCall | None = None,
        checkpointer: BaseCheckpointSaver | None = None,
    ):
        """confirm and cancel may be left out where a write is only proposed, as in an eval."""
        self._run = run
        self._actions = {"confirm": confirm, "cancel": cancel}
        self._saver = checkpointer or InMemorySaver()
        # Waiting proposal id -> the paused thread this process holds for it.
        self._threads: dict[str, str] = {}
        self.graph = self._build()

    def _build(self):
        graph = StateGraph(GraphState)
        graph.add_node("open", self._open)
        graph.add_node("model", self._model)
        graph.add_node("tools", self._tools)
        graph.add_node("finish", self._finish)
        graph.add_node("pause", self._pause)

        def next_of(step: str):
            return lambda state: "finish" if state["work"]["turn"]["stopped_reason"] else step

        def after_write(state: GraphState) -> str:
            return END if state["conversation"]["pending"] is None else "pause"

        graph.add_edge(START, "open")
        graph.add_conditional_edges("open", next_of("model"), ["model", "finish"])
        graph.add_conditional_edges("model", next_of("tools"), ["tools", "finish"])
        graph.add_conditional_edges("tools", next_of("model"), ["model", "finish"])
        graph.add_conditional_edges("finish", after_write, ["pause", END])
        graph.add_conditional_edges("pause", after_write, ["pause", END])
        return graph.compile(checkpointer=self._saver)

    def _open(self, state: GraphState) -> GraphState:
        conversation = conversation_from_data(state["conversation"])
        return _state(conversation, self._run.start(conversation, state["text"]))

    def _model(self, state: GraphState) -> GraphState:
        conversation, work = conversation_from_data(state["conversation"]), _work(state["work"])
        self._run.ask_model(conversation, work)
        return _state(conversation, work)

    def _tools(self, state: GraphState) -> GraphState:
        conversation, work = conversation_from_data(state["conversation"]), _work(state["work"])
        self._run.run_requests(conversation, work)
        return _state(conversation, work)

    def _finish(self, state: GraphState) -> GraphState:
        conversation, work = conversation_from_data(state["conversation"]), _work(state["work"])
        self._run.finish(conversation, work)
        return _state(conversation, work)

    def _pause(self, state: GraphState) -> GraphState:
        # Nothing with an effect may come before interrupt(): the node starts again on resume.
        decision = interrupt({"proposal_id": state["conversation"]["pending"]["id"]})
        conversation = conversation_from_data(state["conversation"])
        self._actions[decision["action"]].execute(conversation, decision["proposal_id"])
        return {"conversation": _thread_data(conversation)}

    def _keep(self, conversation: Conversation, result: dict[str, Any], thread_id: str) -> Turn:
        """Copy the graph's result into the app's conversation; drop a thread that has ended."""
        after = conversation_from_data(result["conversation"])
        conversation.turns[:] = after.turns
        conversation.history[:] = after.history
        conversation.pending = after.pending
        if after.pending is None:
            self._saver.delete_thread(thread_id)
        else:
            self._threads[after.pending.id] = thread_id
        return conversation.turns[-1]

    def _invoke(self, value: Any, thread_id: str) -> dict[str, Any]:
        # A tracing variable in the environment would send the chat to LangSmith.
        with tracing_context(enabled=False):
            return self.graph.invoke(value, _config(thread_id))

    def execute(self, conversation: Conversation, text: str) -> Turn:
        thread_id = uuid.uuid4().hex
        try:
            result = self._invoke(
                {"text": text, "conversation": _thread_data(conversation)}, thread_id
            )
        except Exception:
            self._saver.delete_thread(thread_id)
            raise
        return self._keep(conversation, result, thread_id)

    def _seed(self, conversation: Conversation, thread_id: str) -> None:
        """Build a paused thread from the conversation, as if finish had just run."""
        config = _config(thread_id)
        self.graph.update_state(
            config, {"conversation": _thread_data(conversation)}, as_node="finish"
        )
        self._invoke(None, thread_id)

    def _decide(self, action: str, conversation: Conversation, proposal_id: str) -> Turn:
        pending = waiting_call(conversation, proposal_id)
        thread_id = self._threads.pop(pending.id, "") or pending.turn_id
        if not self.graph.get_state(_config(thread_id)).next:
            self._seed(conversation, thread_id)
        resume = Command(
            resume={"action": action, "proposal_id": proposal_id},
            # The app's record wins over the checkpoint: it may have been restored or changed.
            update={"conversation": _thread_data(conversation)},
        )
        return self._keep(conversation, self._invoke(resume, thread_id), thread_id)

    def confirm(self, conversation: Conversation, proposal_id: str) -> Turn:
        return self._decide("confirm", conversation, proposal_id)

    def cancel(self, conversation: Conversation, proposal_id: str) -> Turn:
        return self._decide("cancel", conversation, proposal_id)

    def forget(self) -> None:
        """Drop every paused thread: a checkpoint holds chat text."""
        for thread_id in list(self._threads.values()):
            self._saver.delete_thread(thread_id)
        self._threads.clear()


class GraphConfirm:
    """confirm as the use case shape the chat page calls."""

    def __init__(self, agent: LangGraphChatAgent):
        self.execute = agent.confirm


class GraphCancel:
    def __init__(self, agent: LangGraphChatAgent):
        self.execute = agent.cancel
