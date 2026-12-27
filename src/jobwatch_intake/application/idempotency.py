"""Layer: application.
Role: Replay a tracker write when the same idempotency key and content arrive again.
Depends on: the standard library and the idempotency port.
"""

from __future__ import annotations

import hashlib
import json
from typing import Callable

from jobwatch_intake.application.ports import IdempotencyRecord, IdempotencyStore


class IdempotencyConflict(Exception):
    """The same key was reused with different content."""


class MissingIdempotencyKey(Exception):
    """A tracker write was called without an idempotency key."""


def fingerprint(payload: dict[str, str]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def replay_or_run(
    store: IdempotencyStore,
    key: str,
    payload: dict[str, str],
    run: Callable[[], dict[str, str]],
) -> dict[str, str]:
    if not isinstance(key, str) or key.strip() == "":
        raise MissingIdempotencyKey("idempotency_key is required")
    key = key.strip()
    digest = fingerprint(payload)
    existing = store.get(key)
    if existing is not None:
        if existing.fingerprint != digest:
            raise IdempotencyConflict(
                "idempotency_key was already used with different content"
            )
        return dict(existing.result)
    result = run()
    store.put(IdempotencyRecord(key=key, fingerprint=digest, result=dict(result)))
    return result
