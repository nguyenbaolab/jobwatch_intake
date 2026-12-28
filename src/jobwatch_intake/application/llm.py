"""Layer: application.
Role: LLM messages, completions, the client port the model adapters share, and LlmError.
Depends on: the standard library.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, Sequence


class LlmError(Exception):
    """A model-backed port could not produce a result: no server, a timeout, or an invalid reply."""


@dataclass(frozen=True)
class LlmMessage:
    role: str
    content: str


@dataclass(frozen=True)
class LlmCompletion:
    text: str
    model: str


class LlmClient(Protocol):
    def complete(self, messages: Sequence[LlmMessage]) -> LlmCompletion:
        """Return one completion or raise LlmError. Production uses an OpenAI-style adapter."""
