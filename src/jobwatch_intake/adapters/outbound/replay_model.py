"""Layer: adapters.outbound.
Role: A fake model that replays the recorded tool requests of one eval case, and a log that keeps
nothing. No network, and no language model.
Depends on: the standard library and application.
"""

from __future__ import annotations

from typing import Any, Sequence

from jobwatch_intake.application.chat import (
    ChatMessage,
    ChatReply,
    ModelEvent,
    ToolEvent,
    ToolRequest,
    ToolSpec,
    TurnEvent,
)


class ReplayModel:
    name = "recorded"

    def __init__(self, steps: Sequence[Sequence[tuple[str, dict[str, Any]]]]):
        """One step is one model reply: the tools it asks for. After the last step it answers."""
        self._steps = list(steps)
        self._replies = 0

    def reply(self, messages: Sequence[ChatMessage], tools: Sequence[ToolSpec]) -> ChatReply:
        number = self._replies
        self._replies += 1
        if number >= len(self._steps):
            return ChatReply("Done.", model=self.name)
        requests = tuple(
            ToolRequest(f"call-{number}-{index}", name, dict(arguments))
            for index, (name, arguments) in enumerate(self._steps[number])
        )
        return ChatReply("", requests, model=self.name)


class NoChatLog:
    def record(self, event: ModelEvent | ToolEvent | TurnEvent) -> None:
        """An eval keeps its own report."""
