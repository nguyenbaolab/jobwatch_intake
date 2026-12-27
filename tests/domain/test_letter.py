"""Layer: test.
Role: Check that letter claims quote the CV and point at a section id.
Depends on: domain.
"""

import pytest

from jobwatch_intake.domain.gold_label import Level
from jobwatch_intake.domain.letter import CoverLetter, InvalidLetter, LetterClaim, check_claims
from jobwatch_intake.domain.profile import CvSection, Profile, SectionKind, SpokenLanguage

JOB_ID = "job-a1abfcca01d0"
CV = (
    "Ada Example, Helsinki.\n"
    "Junior data engineer with 2 years of project work.\n"
    "Skills: Python, SQL and Airflow.\n"
    "Languages: English good, Finnish basic."
)


def _profile() -> Profile:
    return Profile(
        id="profile-fake-ada",
        display_name="Ada Example",
        skills=("python", "sql", "airflow"),
        languages=(SpokenLanguage(name="english", level=Level.good),),
        years_experience=2,
        location="Helsinki",
        sections=(
            CvSection(
                id="cv-skills",
                kind=SectionKind.skill,
                title="Skills",
                text="Skills: Python, SQL and Airflow.",
            ),
        ),
        cv_text=CV,
    )


def _claim(**overrides) -> LetterClaim:
    data = dict(
        sentence="I have used Python, SQL and Airflow.",
        cv_section_id="cv-skills",
        quote="Python, SQL and Airflow",
    )
    data.update(overrides)
    return LetterClaim(**data)


def test_claim_quote_is_a_verbatim_substring_of_the_cv():
    letter = CoverLetter.create(
        JOB_ID,
        "Hello. I have used Python, SQL and Airflow. Thank you.",
        (_claim(),),
        _profile(),
    )
    assert letter.claims[0].quote in _profile().cv_text
    assert letter.claims[0].cv_section_id == "cv-skills"


def test_letter_is_not_created_without_a_cv():
    with pytest.raises(InvalidLetter, match="without a CV"):
        CoverLetter.create(
            JOB_ID,
            "Hello. I have used Python, SQL and Airflow. Thank you.",
            (_claim(),),
            None,
        )


def test_claim_without_a_quote_is_rejected():
    with pytest.raises(InvalidLetter, match="quote"):
        _claim(quote="")


def test_claim_quote_missing_from_the_cv_is_rejected():
    letter = CoverLetter(
        job_id=JOB_ID,
        body="Hello. I have used Java and Spring. Thank you.",
        claims=(
            LetterClaim(
                sentence="I have used Java and Spring.",
                cv_section_id="cv-skills",
                quote="Java and Spring",
            ),
        ),
    )
    with pytest.raises(InvalidLetter, match="verbatim substring of the CV"):
        check_claims(letter, _profile())
