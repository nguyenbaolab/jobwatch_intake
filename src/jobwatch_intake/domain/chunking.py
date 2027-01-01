"""Layer: domain.
Role: Split a person's own documents into pieces to search, and compare two vectors.
Depends on: the standard library.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from enum import Enum
from typing import Sequence

USER_ID_PATTERN = re.compile(r"^user-[a-z0-9-]{1,40}$")
MAX_CHUNK_CHARS = 400


class DocumentKind(str, Enum):
    cv = "cv"
    letter = "letter"
    note = "note"


class InvalidUser(Exception):
    """A user id that does not name one user."""


def check_user_id(user_id: str) -> str:
    if not isinstance(user_id, str) or USER_ID_PATTERN.fullmatch(user_id) is None:
        raise InvalidUser("user id must match ^user-[a-z0-9-]{1,40}$")
    return user_id


@dataclass(frozen=True)
class Chunk:
    doc_id: str
    kind: DocumentKind
    ordinal: int
    text: str


def _split_long(line: str, limit: int) -> list[str]:
    pieces: list[str] = []
    while len(line) > limit:
        cut = line.rfind(" ", 0, limit + 1)
        cut = cut if cut > 0 else limit
        pieces.append(line[:cut].strip())
        line = line[cut:].strip()
    return pieces + ([line] if line else [])


def chunk_text(
    doc_id: str, kind: DocumentKind, text: str, limit: int = MAX_CHUNK_CHARS
) -> list[Chunk]:
    """Whole lines are packed up to limit characters. A longer line is cut between words."""
    chunks: list[str] = []
    current = ""
    for line in text.replace("\r\n", "\n").split("\n"):
        for piece in _split_long(line.strip(), limit):
            if current and len(current) + 1 + len(piece) > limit:
                chunks.append(current)
                current = ""
            current = f"{current}\n{piece}" if current else piece
    if current:
        chunks.append(current)
    return [Chunk(doc_id, kind, number, part) for number, part in enumerate(chunks)]


def cosine(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right):
        raise ValueError("the two vectors have different lengths")
    length = math.sqrt(sum(a * a for a in left)) * math.sqrt(sum(b * b for b in right))
    return 0.0 if length == 0 else sum(a * b for a, b in zip(left, right)) / length
