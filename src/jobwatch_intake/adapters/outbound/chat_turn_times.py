"""Layer: adapters.outbound.
Role: Read how long chat turns took from the chat log.
Depends on: the standard library and domain.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Sequence

from jobwatch_intake.domain.usage import month_of


class ChatTurnTimes:
    def __init__(self, path: Path):
        self._path = path

    def turn_seconds(self, month: str) -> Sequence[float]:
        try:
            lines = self._path.read_text(encoding="utf-8", errors="replace").splitlines()
        except FileNotFoundError:
            return []
        found = []
        for line in lines:
            try:
                row = json.loads(line)
                if row["event"] == "turn" and month_of(datetime.fromisoformat(row["at"])) == month:
                    found.append(float(row["seconds"]))
            except (ValueError, TypeError, KeyError):
                continue
        return found
