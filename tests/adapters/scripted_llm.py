"""An LLM fake that returns one prepared reply per call. It never opens a network connection."""

from __future__ import annotations

from typing import Sequence

from jobwatch_intake.application.llm import LlmCompletion, LlmMessage


class ScriptedLlm:
    def __init__(self, *replies: str):
        self._replies = list(replies)
        self.calls: list[tuple[LlmMessage, ...]] = []

    def complete(self, messages: Sequence[LlmMessage]) -> LlmCompletion:
        self.calls.append(tuple(messages))
        return LlmCompletion(text=self._replies.pop(0), model="scripted")
