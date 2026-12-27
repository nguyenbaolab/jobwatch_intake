"""Layer: application.
Role: LLM messages, completions, and the port both later tasks call.
Depends on: the standard library.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, Sequence


class LlmError(Exception):
    """The LLM port could not produce a completion."""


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
        """Return one completion. Tests use a fake; production uses an OpenAI-style adapter."""
