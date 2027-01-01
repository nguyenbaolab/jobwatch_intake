"""Layer: application.
Role: Reuse the model's reply about a posting for everyone who has the same posting.

The key is a hash of the whole request: the step, the model, and every message. The summary and
extraction requests are built from the posting alone, so a reply can depend on nothing a user
owns, and only someone who sends the same request gets it back. Never use this for a request that
holds a profile, a draft, or a conversation.
Depends on: the standard library, application.llm, and application.usage.
"""

from __future__ import annotations

import hashlib
import json
from typing import Protocol, Sequence

from jobwatch_intake.application.llm import LlmMessage
from jobwatch_intake.application.usage import CostMeter


class ReplyStore(Protocol):
    def get(self, key: str) -> str | None:
        """The stored reply, or None when there is none or it cannot be read."""

    def put(self, key: str, reply: str) -> None:
        """Keep the reply. A failure to write is not an error for the caller."""


def request_key(step: str, model: str, messages: Sequence[LlmMessage]) -> str:
    text = json.dumps(
        [step, model, [[item.role, item.content] for item in messages]],
        ensure_ascii=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(text.encode("ascii")).hexdigest()


class PostingReplies:
    """The cache of one step and one model."""

    def __init__(self, store: ReplyStore, step: str, model: str, meter: CostMeter | None = None):
        self._store = store
        self._step = step
        self._model = model
        self._meter = meter

    def get(self, messages: Sequence[LlmMessage]) -> str | None:
        return self._store.get(request_key(self._step, self._model, messages))

    def used(self) -> None:
        """A stored reply was accepted: count it, at no cost."""
        if self._meter is not None:
            self._meter.record_cache_hit(self._step, self._model)

    def put(self, messages: Sequence[LlmMessage], reply: str) -> None:
        self._store.put(request_key(self._step, self._model, messages), reply)
