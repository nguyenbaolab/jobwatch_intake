"""Layer: application.
Role: Run one labelled message through the real chat turn and record what the model asked for.
Depends on: domain and application.

A write is only proposed, never confirmed, so an eval writes nothing.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Sequence

from jobwatch_intake.application.chat import (
    CHAT_TOOLS,
    ChatMessage,
    ChatModel,
    ChatReply,
    ChatLog,
    Conversation,
    RunChatTurn,
    ToolGateway,
    ToolOutcome,
    ToolRequest,
    ToolSpec,
)
from jobwatch_intake.application.ports import Clock
from jobwatch_intake.domain.trajectory import ActualCall

SEARCH_TOOL = "jobwatch_search_jobs"
SAVE_DRAFT_TOOL = "jobwatch_save_draft"


@dataclass(frozen=True)
class DraftText:
    job_id: str
    text: str


@dataclass(frozen=True)
class CaseRun:
    calls: tuple[ActualCall, ...]
    # Draft texts the model asked to save.
    drafts: tuple[DraftText, ...]
    stopped_reason: str


class _Recorder:
    def __init__(self, model: ChatModel):
        self._model = model
        self.name = model.name
        self.requests: list[ToolRequest] = []

    def reply(self, messages: Sequence[ChatMessage], tools: Sequence[ToolSpec]) -> ChatReply:
        reply = self._model.reply(messages, tools)
        self.requests.extend(reply.tool_requests)
        return reply


def _found(outcome: ToolOutcome) -> frozenset[str]:
    rows = (outcome.structured or {}).get("jobs", [])
    return frozenset(row["job_id"] for row in rows)


class RunTrajectoryCase:
    def __init__(
        self,
        gateway: ToolGateway,
        log: ChatLog,
        clock: Clock,
        timer: Callable[[], float] | None = None,
    ):
        self._gateway = gateway
        self._log = log
        self._clock = clock
        self._timer = timer

    def execute(self, model: ChatModel, message: str) -> CaseRun:
        recorder = _Recorder(model)
        timer = {} if self._timer is None else {"timer": self._timer}
        turn = RunChatTurn(
            recorder, self._gateway, self._log, self._clock, CHAT_TOOLS, **timer
        ).execute(Conversation(), message)
        searches = [
            None if call.outcome.is_error else _found(call.outcome)
            for call in turn.calls
            if call.outcome.name == SEARCH_TOOL
        ]
        calls: list[ActualCall] = []
        drafts: list[DraftText] = []
        for request in recorder.requests:
            jobs = None
            if request.name == SEARCH_TOOL and searches:
                jobs = searches.pop(0)
            if request.name == SAVE_DRAFT_TOOL:
                drafts.append(
                    DraftText(
                        str(request.arguments.get("job_id", "")),
                        str(request.arguments.get("draft_text", "")),
                    )
                )
            calls.append(ActualCall(request.name, dict(request.arguments), jobs))
        return CaseRun(tuple(calls), tuple(drafts), turn.stopped_reason)
