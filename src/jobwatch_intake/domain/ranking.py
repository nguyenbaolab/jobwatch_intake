"""Layer: domain.
Role: precision@k of a ranking by fit score, with ties handled openly.
Depends on: the standard library.

Fit scores are coarse, so several postings often share the score at the cut. Which of them lands in
the top k is then chance. The expected value over every order of the tied postings is reported, with
the lowest and highest value an order could give.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Optional, Sequence


@dataclass(frozen=True)
class PrecisionAtK:
    k: int
    # Postings that were counted: k, or fewer when fewer were labeled.
    considered: int
    expected: Optional[Fraction]
    lowest: Optional[Fraction]
    highest: Optional[Fraction]


def rank_value(score: Optional[int]) -> int:
    """A posting that could not be scored goes last."""
    return -1 if score is None else score


def precision_at_k(items: Sequence[tuple[Optional[int], bool]], k: int = 10) -> PrecisionAtK:
    """items are (score, fits). precision@k = fitting postings among the k highest scores, over k."""
    if k < 1:
        raise ValueError("k must be 1 or more")
    considered = min(k, len(items))
    if considered == 0:
        return PrecisionAtK(k, 0, None, None, None)
    ranked = sorted(items, key=lambda item: rank_value(item[0]), reverse=True)
    cut = rank_value(ranked[considered - 1][0])
    above = [fits for score, fits in ranked if rank_value(score) > cut]
    tied = [fits for score, fits in ranked if rank_value(score) == cut]
    slots = considered - len(above)
    hits_above, hits_tied = sum(above), sum(tied)
    return PrecisionAtK(
        k,
        considered,
        expected=(hits_above + Fraction(slots * hits_tied, len(tied))) / considered,
        lowest=Fraction(hits_above + max(0, slots - (len(tied) - hits_tied)), considered),
        highest=Fraction(hits_above + min(slots, hits_tied), considered),
    )
