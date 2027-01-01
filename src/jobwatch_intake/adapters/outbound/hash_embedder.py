"""Layer: adapters.outbound.
Role: A stand-in for an embedding model: it hashes words into a fixed number of slots.
Depends on: the standard library.

It only matches words that are spelled the same. It knows nothing about meaning or Finnish word
forms, and is here so the retrieval steps can run and be tested without a model.
"""

from __future__ import annotations

import hashlib
import re
from typing import Sequence

DIMENSIONS = 512
_STOP = frozenset(
    "a an and are at did do for from have how i in is it me my of on or the to was what when "
    "where which who with you".split()
)


class HashEmbedder:
    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            vector = [0.0] * DIMENSIONS
            for word in re.findall(r"[^\W_]+", text.casefold()):
                if word not in _STOP:
                    digest = hashlib.sha256(word.encode("utf-8")).digest()
                    vector[int.from_bytes(digest[:4], "big") % DIMENSIONS] += 1.0
            vectors.append(vector)
        return vectors
