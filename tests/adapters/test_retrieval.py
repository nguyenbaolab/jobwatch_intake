"""The store contract runs on the in-memory store here and on PostgreSQL in test_pg_chunk_store."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from jobwatch_intake.__main__ import main
from jobwatch_intake.adapters.outbound.hash_embedder import HashEmbedder
from jobwatch_intake.adapters.outbound.memory_chunk_store import MemoryChunkStore
from jobwatch_intake.application.import_cv import MAX_BYTES
from jobwatch_intake.application.retrieval import IndexDocument, Retrieve
from jobwatch_intake.domain.chunking import (
    DocumentKind,
    InvalidUser,
    chunk_text,
    cosine,
)
from store_contract import check_store_contract

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def test_the_memory_store_keeps_the_contract():
    check_store_contract(MemoryChunkStore())


def test_chunks_keep_every_word_and_stay_within_the_limit():
    text = "first line\n\n" + "word " * 100 + "\nlast line"
    chunks = chunk_text("d", DocumentKind.note, text, limit=60)
    assert all(len(chunk.text) <= 60 for chunk in chunks)
    assert [chunk.ordinal for chunk in chunks] == list(range(len(chunks)))
    assert " ".join(chunk.text for chunk in chunks).split() == text.split()
    assert chunk_text("d", DocumentKind.note, " \n ") == []


def test_vectors_of_different_length_are_refused():
    with pytest.raises(ValueError):
        cosine([1.0], [1.0, 2.0])


@pytest.mark.parametrize("user", ("", "ada", "user-", "user-a b", None))
def test_a_bad_user_id_is_refused(user):
    store = MemoryChunkStore()
    with pytest.raises(InvalidUser):
        Retrieve(HashEmbedder(), store).execute(user, "python")
    with pytest.raises(InvalidUser):
        IndexDocument(HashEmbedder(), store).execute(user, "d", DocumentKind.note, "python")


def test_retrieve_command_searches_cv_and_notes(tmp_path, capsys):
    shutil.copyfile(EXAMPLES / "profile.json", tmp_path / "profile.json")
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "talk.txt").write_text("They asked about Kubernetes.", encoding="utf-8")
    assert main(["retrieve", "Kubernetes", "--data", str(tmp_path)]) == 0
    assert "note note-talk" in capsys.readouterr().out


def test_retrieve_command_refuses_a_note_larger_than_the_limit(tmp_path, capsys):
    shutil.copyfile(EXAMPLES / "profile.json", tmp_path / "profile.json")
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "big.txt").write_bytes(b"a" * (MAX_BYTES + 1))
    assert main(["retrieve", "Kubernetes", "--data", str(tmp_path)]) == 2
    assert "larger than 5 MB" in capsys.readouterr().err
