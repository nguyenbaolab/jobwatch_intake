"""Layer: test.
Role: precision@k worked out by hand, with and without tied scores.
Depends on: domain.
"""

from fractions import Fraction

import pytest

from jobwatch_intake.domain.ranking import precision_at_k


def test_twelve_postings_by_hand():
    # Top 10 of these twelve fit: yes yes yes no yes no yes no no yes = 6 of 10.
    scores = [95, 90, 88, 80, 75, 70, 65, 60, 55, 50, 40, 30]
    fits = [1, 1, 1, 0, 1, 0, 1, 0, 0, 1, 1, 0]
    result = precision_at_k([(score, bool(fit)) for score, fit in zip(scores, fits)])
    assert (result.considered, result.expected) == (10, Fraction(6, 10))
    assert result.lowest == result.highest == Fraction(6, 10)


def test_a_tie_at_the_cut_is_averaged():
    # One above the cut, then three tied at 50 for the one remaining place, two of them fit.
    items = [(90, True), (50, True), (50, False), (50, True), (10, True)]
    result = precision_at_k(items, k=2)
    assert result.expected == (1 + Fraction(2, 3)) / 2
    assert (result.lowest, result.highest) == (Fraction(1, 2), 1)


def test_fewer_postings_than_k_and_unscored_ones_last():
    result = precision_at_k([(None, True), (0, False)], k=10)
    assert (result.considered, result.expected) == (2, Fraction(1, 2))
    assert precision_at_k([(None, True), (0, False)], k=1).expected == 0


def test_nothing_to_rank_is_not_zero():
    assert precision_at_k([]).expected is None
    with pytest.raises(ValueError):
        precision_at_k([(1, True)], k=0)
