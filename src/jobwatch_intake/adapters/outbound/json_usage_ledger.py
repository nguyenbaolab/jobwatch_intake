"""Layer: adapters.outbound.
Role: Append one JSON line for each model use, and read them back. No text is written.
Depends on: the standard library, application, and domain.
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Sequence

from jobwatch_intake.domain.usage import UsageEntry

_log = logging.getLogger(__name__)
_LOCK = threading.Lock()


class JsonUsageLedger:
    def __init__(self, path: Path):
        self._path = path

    def append(self, entry: UsageEntry) -> None:
        row = {**asdict(entry), "at": entry.at.isoformat()}
        try:
            with _LOCK:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                with self._path.open("a", encoding="utf-8", newline="\n") as handle:
                    handle.write(json.dumps(row) + "\n")
        except OSError:
            # The model has already answered; its result is not thrown away.
            _log.warning("the usage ledger could not be written", exc_info=True)

    def entries(self) -> Sequence[UsageEntry]:
        try:
            lines = self._path.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return []
        found = []
        damaged = 0
        for line in lines:
            try:
                row = json.loads(line)
                row["at"] = datetime.fromisoformat(row["at"])
                found.append(UsageEntry(**row))
            except (ValueError, TypeError, KeyError):
                damaged += 1
        if damaged:
            _log.warning("%d damaged line(s) in the usage ledger are not counted", damaged)
        return found
