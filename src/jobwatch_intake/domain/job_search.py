"""Layer: domain.
Role: Rank postings by words (BM25), and merge two rankings with reciprocal rank fusion.
Depends on: the standard library.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Mapping, Sequence

K1 = 1.2
B = 0.75
RRF_K = 60
_STOP = frozenset("a an and are at be for in is it of on or our the to we with you your".split())

# (doc id, score), best first. Only documents that matched are listed.
Ranking = list[tuple[str, float]]


def words(text: str) -> list[str]:
    return [word for word in re.findall(r"[^\W_]+", text.casefold()) if word not in _STOP]


def best_first(scores: Mapping[str, float]) -> Ranking:
    """Only positive scores. Equal scores are ordered by id, so the order is stable."""
    return sorted(
        ((doc_id, score) for doc_id, score in scores.items() if score > 0),
        key=lambda item: (-item[1], item[0]),
    )


def bm25(query: str, documents: Mapping[str, str]) -> Ranking:
    """Full-text ranking: rare words count more, long documents are held back.

    Words match only when spelled the same; there is no stemming.
    """
    counts = {doc_id: Counter(words(text)) for doc_id, text in documents.items()}
    if not counts:
        return []
    average = sum(sum(count.values()) for count in counts.values()) / len(counts) or 1.0
    scores = dict.fromkeys(counts, 0.0)
    for term in set(words(query)):
        having = sum(term in count for count in counts.values())
        if not having:
            continue
        weight = math.log(1 + (len(counts) - having + 0.5) / (having + 0.5))
        for doc_id, count in counts.items():
            found = count[term]
            if found:
                length = sum(count.values()) / average
                scores[doc_id] += weight * found * (K1 + 1) / (found + K1 * (1 - B + B * length))
    return best_first(scores)


def reciprocal_rank_fusion(rankings: Sequence[Ranking], k: int = RRF_K) -> Ranking:
    """Each list gives 1 / (k + place). Only places are used, so unlike scores can be merged."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for place, (doc_id, _) in enumerate(ranking, start=1):
            scores[doc_id] = scores.get(doc_id, 0.0) + 1 / (k + place)
    return best_first(scores)
