"""Layer: adapters.outbound.
Role: Append one JSON line of numbers for each model call, tool call, and chat turn. No message
text, arguments, or results are written. Cost is worked out only when both the token counts and
the two prices are known.
Depends on: the standard library and application.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from dataclasses import asdict
from pathlib import Path

from jobwatch_intake.application.chat import ModelEvent, ToolEvent, TurnEvent

ENV_PRICE_IN = "JOBWATCH_LLM_PRICE_IN_PER_MTOK"
ENV_PRICE_OUT = "JOBWATCH_LLM_PRICE_OUT_PER_MTOK"

_KINDS = {ModelEvent: "model", ToolEvent: "tool", TurnEvent: "turn"}
_log = logging.getLogger(__name__)


def _price(name: str) -> float | None:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        value = -1.0
    if not 0 <= value < float("inf"):
        _log.warning("%s is not a price; cost is not worked out", name)
        return None
    return value


class JsonChatLog:
    def __init__(
        self, path: Path, price_in: float | None = None, price_out: float | None = None
    ):
        """Prices are US dollars for one million tokens."""
        self._path = path
        self._price_in = price_in
        self._price_out = price_out
        self._lock = threading.Lock()

    @classmethod
    def from_env(cls, path: Path) -> JsonChatLog:
        return cls(path, _price(ENV_PRICE_IN), _price(ENV_PRICE_OUT))

    def _cost(self, event: ModelEvent) -> float | None:
        counts = (event.prompt_tokens, event.completion_tokens, self._price_in, self._price_out)
        if any(value is None for value in counts):
            return None
        return (
            event.prompt_tokens * self._price_in + event.completion_tokens * self._price_out
        ) / 1_000_000

    def record(self, event: ModelEvent | ToolEvent | TurnEvent) -> None:
        row = {"event": _KINDS[type(event)], **asdict(event)}
        row["at"] = event.at.isoformat()
        row["seconds"] = round(event.seconds, 6)
        if isinstance(event, ModelEvent):
            row["cost_usd"] = self._cost(event)
        try:
            with self._lock:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                with self._path.open("a", encoding="utf-8", newline="\n") as handle:
                    handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError:
            # A full disk must not hide the result of a write that already happened.
            _log.warning("the chat log could not be written", exc_info=True)
