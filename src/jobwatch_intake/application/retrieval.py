"""Layer: application.
Role: Index a user's documents and find the pieces closest to a question, through ports.
Depends on: the standard library, domain, and application.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, Sequence

from jobwatch_intake.domain.chunking import (
    Chunk,
    DocumentKind,
    check_user_id,
    chunk_text,
    cosine,
)


class Embedder(Protocol):
    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """One vector per text, all of the same length."""


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float


class ChunkStore(Protocol):
    """Every call is for one user, and sees and changes only that user's chunks."""

    def replace(
        self, user_id: str, doc_id: str, items: Sequence[tuple[Chunk, Sequence[float]]]
    ) -> None:
        """Keep these chunks as the whole of one document. No items removes the document."""

    def search(self, user_id: str, vector: Sequence[float], limit: int) -> list[Hit]:
        """The closest chunks, best first. A chunk with nothing in common is left out."""


def rank(
    vector: Sequence[float], rows: Sequence[tuple[Chunk, Sequence[float]]], limit: int
) -> list[Hit]:
    """The ranking every store uses until a database with a vector index does it."""
    hits = [Hit(chunk, cosine(vector, stored)) for chunk, stored in rows]
    hits = [hit for hit in hits if hit.score > 0]
    hits.sort(key=lambda hit: (-hit.score, hit.chunk.doc_id, hit.chunk.ordinal))
    return hits[: max(0, limit)]


class IndexDocument:
    def __init__(self, embedder: Embedder, store: ChunkStore):
        self._embedder = embedder
        self._store = store

    def execute(self, user_id: str, doc_id: str, kind: DocumentKind, text: str) -> int:
        """Return how many chunks the document now has."""
        check_user_id(user_id)
        chunks = chunk_text(doc_id, kind, text)
        vectors = self._embedder.embed([chunk.text for chunk in chunks])
        self._store.replace(user_id, doc_id, list(zip(chunks, vectors)))
        return len(chunks)


class Retrieve:
    def __init__(self, embedder: Embedder, store: ChunkStore):
        self._embedder = embedder
        self._store = store

    def execute(self, user_id: str, query: str, limit: int = 3) -> list[Hit]:
        check_user_id(user_id)
        if not query.strip():
            return []
        return self._store.search(user_id, self._embedder.embed([query])[0], limit)
