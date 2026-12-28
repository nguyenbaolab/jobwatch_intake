"""Layer: adapters.outbound.
Role: In-memory LLM for tests. It never opens a network connection.
Depends on: application.
"""

from __future__ import annotations

from typing import Sequence

from jobwatch_intake.application.llm import LlmCompletion, LlmMessage


class FakeLlm:
    def __init__(self, reply: str = "fake completion", model: str = "fake"):
        self._reply = reply
        self._model = model
        self.calls: list[tuple[LlmMessage, ...]] = []

    def complete(self, messages: Sequence[LlmMessage]) -> LlmCompletion:
        self.calls.append(tuple(messages))
        return LlmCompletion(text=self._reply, model=self._model)
