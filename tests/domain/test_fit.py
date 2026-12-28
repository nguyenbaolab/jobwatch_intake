"""Layer: test.
Role: Check that fit reasons quote the posting verbatim.
Depends on: domain.
"""

import pytest

from jobwatch_intake.domain.fit import FitAssessment, FitReason, InvalidFit

JOB_ID = "job-a1abfcca01d0"
TEXT = "You will work with Python, SQL and Airflow on a daily basis."


def test_reason_quote_is_a_verbatim_substring_of_the_job_text():
    assessment = FitAssessment.create(
        JOB_ID,
        TEXT,
        (FitReason(statement="The posting asks for Python.", quote="Python, SQL and Airflow"),),
    )
    assert assessment.reasons[0].quote in TEXT


def test_an_assessment_may_have_only_warnings():
    assessment = FitAssessment.create(JOB_ID, TEXT, (), score=100, warnings=("Nothing to quote.",))
    assert assessment.reasons == ()
    assert assessment.warnings == ("Nothing to quote.",)


def test_reason_without_a_quote_is_rejected():
    with pytest.raises(InvalidFit, match="quote"):
        FitReason(statement="Looks like a match.", quote="  ")


def test_quote_missing_from_the_job_text_is_rejected():
    with pytest.raises(InvalidFit, match="verbatim substring"):
        FitAssessment.create(
            JOB_ID,
            TEXT,
            (FitReason(statement="The posting asks for Java.", quote="Java and Spring"),),
        )
