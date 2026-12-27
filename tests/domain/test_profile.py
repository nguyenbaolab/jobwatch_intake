"""Layer: test.
Role: Check profile and CV-section rules without touching the filesystem.
Depends on: domain.
"""

import pytest

from jobwatch_intake.domain.gold_label import Level
from jobwatch_intake.domain.profile import (
    CvSection,
    InvalidProfile,
    Profile,
    SectionKind,
    SpokenLanguage,
)

CV = (
    "Ada Example, Helsinki.\n"
    "Junior data engineer with 2 years of project work.\n"
    "Skills: Python, SQL and Airflow.\n"
    "Languages: English good, Finnish basic.\n"
    "Experience: built retail data pipelines with Python and SQL at Example Labs Oy.\n"
    "Education: BSc Information Systems, Example University."
)


def _section(**overrides) -> CvSection:
    data = dict(
        id="cv-skills",
        kind=SectionKind.skill,
        title="Skills",
        text="Skills: Python, SQL and Airflow.",
    )
    data.update(overrides)
    return CvSection(**data)


def _profile(**overrides) -> Profile:
    data = dict(
        id="profile-fake-ada",
        display_name="Ada Example",
        skills=("Python", "SQL", "Airflow"),
        languages=(
            SpokenLanguage(name="English", level=Level.good),
            SpokenLanguage(name="Finnish", level=Level.basic),
        ),
        years_experience=2,
        location="Helsinki",
        sections=(
            _section(),
            _section(
                id="cv-summary",
                kind=SectionKind.summary,
                title="Summary",
                text="Junior data engineer with 2 years of project work.",
            ),
        ),
        cv_text=CV,
    )
    data.update(overrides)
    return Profile(**data)


def test_profile_normalizes_skills_and_keeps_section_ids():
    profile = _profile()
    assert profile.skills == ("python", "sql", "airflow")
    assert profile.section("cv-skills").text == "Skills: Python, SQL and Airflow."
    assert profile.contains_quote("Python, SQL and Airflow")


def test_empty_skill_is_rejected():
    with pytest.raises(InvalidProfile, match="skill is empty"):
        _profile(skills=("python", "  "))


def test_duplicate_section_id_is_rejected():
    with pytest.raises(InvalidProfile, match="section id is duplicated"):
        _profile(sections=(_section(), _section(title="Other skills")))


def test_section_text_must_be_in_the_cv():
    with pytest.raises(InvalidProfile, match="verbatim substring"):
        _profile(sections=(_section(text="This sentence is not in the CV."),))


def test_years_outside_range_are_rejected():
    with pytest.raises(InvalidProfile, match="years_experience"):
        _profile(years_experience=31)


def test_unknown_section_id_is_rejected():
    profile = _profile()
    with pytest.raises(InvalidProfile, match="does not exist"):
        profile.section("cv-missing")
