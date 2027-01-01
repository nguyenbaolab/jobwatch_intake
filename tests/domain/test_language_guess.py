"""Layer: test.
Role: The language guess answers only when one language clearly leads.
Depends on: domain.
"""

import pytest

from jobwatch_intake.domain.job_posting import Language
from jobwatch_intake.domain.language_guess import guess_language


@pytest.mark.parametrize(
    ("text", "language"),
    (
        ("We are looking for you to join the team and work with our data.", Language.en),
        ("Etsimme kehittäjää, joka viihtyy tiimissä ja haluaa oppia sekä kasvaa meillä.", Language.fi),
        ("Vi söker dig som vill arbeta med data och utveckla det tillsammans med oss.", Language.sv),
    ),
)
def test_a_clear_text_is_recognized(text, language):
    assert guess_language(text) == language


@pytest.mark.parametrize("text", ("", "Data Engineer Helsinki", "the and of ja että sekä"))
def test_an_unclear_text_stays_unknown(text):
    assert guess_language(text) is None
