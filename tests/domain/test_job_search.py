"""Layer: test.
Role: BM25 ordering, reciprocal rank fusion, and the scores of a compared ranking.
Depends on: application and domain.
"""

import pytest

from jobwatch_intake.application.job_search import score_ranking
from jobwatch_intake.domain.job_search import bm25, reciprocal_rank_fusion


def test_a_rare_word_counts_more_than_a_common_one():
    documents = {"a": "python python", "b": "python airflow", "c": "python sql"}
    assert [doc for doc, _ in bm25("python airflow", documents)][0] == "b"


def test_documents_without_any_query_word_are_left_out():
    assert bm25("rust", {"a": "python"}) == []
    assert bm25("python", {}) == []
    assert bm25("the and of", {"a": "the and of"}) == []


def test_fusion_uses_places_and_breaks_ties_by_id():
    first = [("a", 9.0), ("b", 1.0)]
    second = [("b", 0.9), ("c", 0.1)]
    merged = reciprocal_rank_fusion((first, second))
    assert [doc for doc, _ in merged] == ["b", "a", "c"]
    assert merged[0][1] == pytest.approx(1 / 62 + 1 / 61)
    assert [doc for doc, _ in reciprocal_rank_fusion(([("z", 1)], [("a", 1)]))] == ["a", "z"]


def test_scores_count_what_was_not_found():
    score = score_ranking(["x", "a"], {"a", "b"}, pool=10, k=5)
    assert (score.precision, score.recall, score.reciprocal_rank) == (0.2, 0.5, 0.5)
    assert score_ranking([], {"a"}, pool=3, k=5).reciprocal_rank == 0.0
    with pytest.raises(ValueError):
        score_ranking(["a"], set(), pool=1, k=5)
