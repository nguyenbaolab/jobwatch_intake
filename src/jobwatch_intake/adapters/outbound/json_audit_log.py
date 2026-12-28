"""Layer: adapters.outbound.
Role: Append tracker audit rows to one JSONL file. Rows are never rewritten.
Depends on: the standard library and application.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from jobwatch_intake.application.audit import STATUS_CHANGE, AuditEntry


class JsonAuditLog:
    def __init__(self, path: Path):
        self._path = path

    def append(self, entry: AuditEntry) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        row = {
            "actor": entry.actor,
            "at": entry.at.isoformat(),
            "application_id": entry.application_id,
            "from_status": entry.from_status,
            "to_status": entry.to_status,
            "action": entry.action,
        }
        with self._path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    def list_all(self) -> tuple[AuditEntry, ...]:
        if not self._path.exists():
            return ()
        found: list[AuditEntry] = []
        for line in self._path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            data = json.loads(line)
            found.append(
                AuditEntry(
                    actor=str(data["actor"]),
                    at=datetime.fromisoformat(str(data["at"])),
                    application_id=str(data["application_id"]),
                    from_status=str(data["from_status"]),
                    to_status=str(data["to_status"]),
                    action=str(data.get("action", STATUS_CHANGE)),
                )
            )
        return tuple(found)
