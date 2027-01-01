"""Layer: application.
Role: LLM messages, completions, the client port the model adapters share, and LlmError.
Depends on: the standard library.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, Sequence


class LlmError(Exception):
    """A model-backed port could not produce a result: no server, a timeout, or an invalid reply."""


class InvalidReply(LlmError):
    """The model answered, but the reply breaks the format it was asked for."""


class LlmUnavailable(LlmError):
    """No answer for now: no server, a timeout, or a busy server. A later try may work."""


@dataclass(frozen=True)
class LlmMessage:
    role: str
    content: str


@dataclass(frozen=True)
class LlmCompletion:
    text: str
    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class LlmClient(Protocol):
    def complete(self, messages: Sequence[LlmMessage]) -> LlmCompletion:
        """Return one completion or raise LlmError. Production uses an OpenAI-style adapter."""
