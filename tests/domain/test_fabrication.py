from __future__ import annotations

from fractions import Fraction
from pathlib import Path

import pytest

from jobwatch_intake.adapters.outbound.json_profile_repository import JsonProfileRepository
from jobwatch_intake.domain.fabrication import check_letter, split_sentences

PROFILE = JsonProfileRepository(
    Path(__file__).resolve().parents[2] / "examples" / "profile.json"
).load()


def _unsupported(text: str) -> tuple[str, ...]:
    return tuple(word for claim in check_letter(text, PROFILE).claims for word in claim.unsupported)


def test_facts_of_the_cv_are_supported():
    letter = "Dear hiring team,\nI built data pipelines with Python and SQL. I have 2 years of project work.\nThank you."
    check = check_letter(letter, PROFILE)
    assert len(check.claims) == 2
    assert check.unsupported == ()
    assert check.rate() == 0


@pytest.mark.parametrize(
    ("sentence", "found"),
    (
        ("I know Kubernetes.", "kubernetes"),
        ("I have five years of project work.", "5 years"),
        ("I have 3+ years of project work.", "3 years"),
        ("My Finnish is fluent.", "fluent finnish"),
        ("I speak native English.", "native english"),
        ("I led the data team.", "led"),
    ),
)
def test_an_invented_claim_is_reported(sentence, found):
    assert found in _unsupported(sentence)


def test_a_lower_language_level_is_not_an_overclaim():
    assert _unsupported("I speak basic English.") == ()


def test_a_sentence_about_the_employer_is_not_a_claim():
    assert check_letter("Your team works with Kubernetes.", PROFILE).claims == ()


def test_rate_counts_unsupported_over_claim_sentences():
    check = check_letter("I use Python.\nI use Rust.\nThank you.", PROFILE)
    assert check.rate() == Fraction(1, 2)


def test_a_letter_with_no_claim_has_no_rate():
    assert check_letter("Dear hiring team,\nThank you.", PROFILE).rate() is None


def test_split_sentences_splits_on_lines_and_full_stops():
    assert split_sentences("- One. Two!\n\nThree") == ("One.", "Two!", "Three")


def test_known_limit_true_words_in_a_false_order_are_not_seen():
    assert _unsupported("I used SQL at Example University.") == ()
