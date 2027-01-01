"""Layer: adapters.outbound.
Role: Keep chunks in memory, apart per user. Nothing is written to disk.
Depends on: the standard library, application, and domain.
"""

from __future__ import annotations

from typing import Sequence

from jobwatch_intake.application.retrieval import Hit, rank
from jobwatch_intake.domain.chunking import Chunk, check_user_id


class MemoryChunkStore:
    def __init__(self) -> None:
        self._users: dict[str, dict[str, list[tuple[Chunk, list[float]]]]] = {}

    def replace(
        self, user_id: str, doc_id: str, items: Sequence[tuple[Chunk, Sequence[float]]]
    ) -> None:
        documents = self._users.setdefault(check_user_id(user_id), {})
        documents.pop(doc_id, None)
        if items:
            documents[doc_id] = [(chunk, list(vector)) for chunk, vector in items]

    def search(self, user_id: str, vector: Sequence[float], limit: int) -> list[Hit]:
        documents = self._users.get(check_user_id(user_id), {})
        return rank(vector, [row for rows in documents.values() for row in rows], limit)
