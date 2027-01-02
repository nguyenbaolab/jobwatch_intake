"""Layer: adapters.outbound.
Role: Keep tracker idempotency records in one JSON file.
Depends on: the standard library and application.
"""

from __future__ import annotations

from pathlib import Path

from jobwatch_intake.adapters.outbound.atomic_json import read_json, write_json
from jobwatch_intake.application.ports import (
    IdempotencyRecord,
    UnreadableIdempotencyRecords,
)


class JsonIdempotencyStore:
    def __init__(self, path: Path):
        self._path = path

    def _load(self) -> dict[str, dict[str, object]]:
        if not self._path.exists():
            return {}
        try:
            data = read_json(self._path)
        except (ValueError, RecursionError) as exc:
            raise UnreadableIdempotencyRecords() from exc
        if not isinstance(data, dict):
            raise UnreadableIdempotencyRecords()
        return data

    def get(self, key: str) -> IdempotencyRecord | None:
        row = self._load().get(key)
        if not isinstance(row, dict):
            return None
        result = row.get("result")
        fingerprint = row.get("fingerprint")
        if not isinstance(result, dict) or not isinstance(fingerprint, str):
            return None
        typed = {str(name): str(value) for name, value in result.items()}
        return IdempotencyRecord(key=key, fingerprint=fingerprint, result=typed)

    def put(self, record: IdempotencyRecord) -> None:
        data = self._load()
        data[record.key] = {
            "fingerprint": record.fingerprint,
            "result": dict(record.result),
        }
        write_json(self._path, data)
