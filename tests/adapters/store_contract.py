"""Layer: test.
Role: What every ChunkStore must do, including keeping two users apart.
Depends on: application and domain.
"""

from __future__ import annotations

from jobwatch_intake.application.retrieval import ChunkStore
from jobwatch_intake.domain.chunking import Chunk, DocumentKind


def _item(doc_id: str, text: str, vector: list[float], ordinal: int = 0):
    return Chunk(doc_id, DocumentKind.note, ordinal, text), vector


def _found(store: ChunkStore, user: str, vector=(1.0, 1.0)) -> list[str]:
    return [hit.chunk.text for hit in store.search(user, vector, 10)]


def check_store_contract(store: ChunkStore) -> None:
    a, b = "user-a", "user-b"
    store.replace(a, "doc", [_item("doc", "a first", [1.0, 0.0]), _item("doc", "a second", [0.0, 1.0], 1)])
    # The same document id for another user is another document.
    store.replace(b, "doc", [_item("doc", "b first", [1.0, 0.0])])
    assert sorted(_found(store, a)) == ["a first", "a second"]
    assert _found(store, b) == ["b first"]
    assert [hit.chunk.text for hit in store.search(a, [1.0, 0.1], 1)] == ["a first"]
    assert _found(store, a, (0.0, 0.0)) == []

    store.replace(a, "doc", [_item("doc", "a rewritten", [1.0, 1.0])])
    assert _found(store, a) == ["a rewritten"]
    store.replace(a, "doc", [])
    assert _found(store, a) == []
    assert _found(store, b) == ["b first"]
    assert _found(store, "user-nobody") == []
