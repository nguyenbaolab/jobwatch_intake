"""Layer: test.
Role: Check that only words really in the posting count as evidence.
Depends on: domain.
"""

import unicodedata

import pytest

from jobwatch_intake.domain.evidence import Evidence, locate_quote, verified_evidence

TEXT = "We use JavaScript and C++ daily.\nEdellytämme   sujuvaa\nsuomen kielen taitoa."


@pytest.mark.parametrize(
    ("quote", "span"),
    (
        ("edellytämme sujuvaa suomen", "Edellytämme   sujuvaa\nsuomen"),
        ("  EDELLYTÄMME SUJUVAA ", "Edellytämme   sujuvaa"),
        ("JavaScript and C++", "JavaScript and C++"),
        ("daily.", "daily."),
    ),
)
def test_case_and_white_space_are_ignored_and_the_posting_wording_is_returned(quote, span):
    assert locate_quote(TEXT, quote) == span
    assert span in TEXT


@pytest.mark.parametrize(
    "quote",
    (
        "Java",
        "Script and",
        "sujuvaa suomea",
        "Edellytämme erinomaista",
        "Edellytamme sujuvaa",
        "...",
        "",
        "   ",
        None,
        7,
    ),
)
def test_a_part_of_a_word_a_near_miss_or_no_words_is_not_evidence(quote):
    assert locate_quote(TEXT, quote) is None


@pytest.mark.parametrize(("stored", "quoted"), (("NFC", "NFD"), ("NFD", "NFC")))
def test_composed_and_decomposed_accents_match(stored, quoted):
    text = unicodedata.normalize(stored, TEXT)
    span = locate_quote(text, unicodedata.normalize(quoted, "sujuvaa\nsuomen"))
    assert span is not None and span in text
    span = locate_quote(text, unicodedata.normalize(quoted, "Edellytämme"))
    assert span is not None and span in text


def test_a_bare_letter_does_not_match_the_base_of_a_decomposed_accent():
    text = unicodedata.normalize("NFD", "Työ on toimistolla.")
    assert locate_quote(text, "Tyo") is None


def test_verified_evidence_drops_what_the_posting_does_not_say():
    kept = verified_evidence(
        TEXT,
        (
            Evidence("finnish", "Finnish is required."),
            Evidence("city", "javascript"),
            Evidence("city", "daily"),
        ),
    )
    assert kept == (Evidence("city", "JavaScript"),)
