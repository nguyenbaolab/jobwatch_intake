"""Layer: test.
Role: The letter and suggestion use cases refuse to run without a CV.
Depends on: application and domain.
"""

import pytest

from jobwatch_intake.application.draft_letter import DraftLetter
from jobwatch_intake.application.suggest_cv import SuggestCv
from jobwatch_intake.domain.letter import InvalidLetter, compose_letter
from tests.application.letter_fixtures import extraction, job, profile


def test_draft_letter_returns_the_composed_letter():
    letter = DraftLetter().execute(job(), profile(), extraction())
    assert letter == compose_letter(job(), profile(), extraction())
    assert "- Skills: Python, SQL and Airflow." in letter.body


def test_draft_letter_is_not_created_without_a_cv():
    with pytest.raises(InvalidLetter, match="without a CV"):
        DraftLetter().execute(job(), None, extraction())


def test_cv_suggestions_are_not_created_without_a_cv():
    with pytest.raises(InvalidLetter, match="without a CV"):
        SuggestCv().execute(None, extraction())
