"""Layer: application.
Role: Rank postings for a query by full text, by vector, or by both, and compare the three
on postings a person marked fit or not fit. It only reads.
Depends on: the standard library, domain, and application.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Mapping, Sequence

from jobwatch_intake.application.retrieval import Embedder
from jobwatch_intake.domain.chunking import cosine
from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.job_search import (
    Ranking,
    best_first,
    bm25,
    reciprocal_rank_fusion,
)


class Method(str, Enum):
    fulltext = "fulltext"
    vector = "vector"
    rrf = "rrf"


def posting_text(job: JobPosting) -> str:
    return "\n".join((job.title, job.company, job.location or "", job.text))


class RankPostings:
    def __init__(self, embedder: Embedder):
        self._embedder = embedder

    def execute(self, query: str, documents: Mapping[str, str]) -> dict[Method, Ranking]:
        """documents maps an id to its text. Postings that match nothing are left out."""
        if not query.strip() or not documents:
            return {method: [] for method in Method}
        words = bm25(query, documents)
        ids = list(documents)
        vectors = self._embedder.embed([query, *(documents[doc_id] for doc_id in ids)])
        nearest = best_first(
            {doc_id: cosine(vectors[0], vector) for doc_id, vector in zip(ids, vectors[1:])}
        )
        return {
            Method.fulltext: words,
            Method.vector: nearest,
            Method.rrf: reciprocal_rank_fusion((words, nearest)),
        }


@dataclass(frozen=True)
class MethodScore:
    precision: float
    recall: float
    reciprocal_rank: float


def score_ranking(ids: Sequence[str], fitting: set[str], pool: int, k: int) -> MethodScore:
    """ids is the ranking, best first. pool is how many postings were there to rank.

    A posting that matched nothing is not in ids and counts as not found.
    """
    if k < 1 or pool < 1 or not fitting:
        raise ValueError("needs k of 1 or more, postings, and at least one that fits")
    found = sum(doc_id in fitting for doc_id in ids[:k])
    first = next((place for place, doc_id in enumerate(ids, start=1) if doc_id in fitting), None)
    return MethodScore(
        precision=found / min(k, pool),
        recall=found / len(fitting),
        reciprocal_rank=0.0 if first is None else 1 / first,
    )


def compare_methods(
    ranker: RankPostings,
    cases: Sequence[tuple[str, Mapping[str, str], set[str]]],
    k: int = 5,
) -> dict[Method, MethodScore]:
    """The mean over cases of (query, documents, ids that fit)."""
    scores: dict[Method, list[MethodScore]] = {method: [] for method in Method}
    for query, documents, fitting in cases:
        for method, ranking in ranker.execute(query, documents).items():
            ids = [doc_id for doc_id, _ in ranking]
            scores[method].append(score_ranking(ids, fitting, len(documents), k))
    count = len(cases)
    if not count:
        raise ValueError("no cases to compare")
    return {
        method: MethodScore(
            sum(item.precision for item in items) / count,
            sum(item.recall for item in items) / count,
            sum(item.reciprocal_rank for item in items) / count,
        )
        for method, items in scores.items()
    }
