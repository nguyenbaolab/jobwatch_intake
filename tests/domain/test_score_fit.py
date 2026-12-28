"""Layer: test.
Role: Check the pure fit score, its parts, its quoted reasons, and its warnings.
Depends on: domain.
"""

from dataclasses import replace
from datetime import date, datetime, timezone

import pytest

from jobwatch_intake.domain.evidence import Evidence, skill_requirement
from jobwatch_intake.domain.fit import (
    FIT_THRESHOLD,
    LANGUAGE_WEIGHT,
    LOCATION_WEIGHT,
    NO_REQUIREMENTS,
    NOT_BACKED,
    SCORING_VERSION,
    SKILL_WEIGHT,
    YEARS_WEIGHT,
    FitAssessment,
    ScorePart,
    score_fit,
)
from jobwatch_intake.domain.gold_label import LanguageNeed, Level, Requirement, WorkMode
from jobwatch_intake.domain.job_posting import JobPosting, Language
from jobwatch_intake.domain.profile import CvSection, Profile, SectionKind, SpokenLanguage
from jobwatch_intake.domain.scoring import Extraction

WHEN = datetime(2026, 11, 22, 16, 58, 6, tzinfo=timezone.utc)
HELSINKI_TEXT = (
    "Junior Data Engineer, Example Analytics Oy, Helsinki (hybrid)\n\n"
    "We build data pipelines for retail customers in the Nordics. You will join a team of five "
    "and work with Python, SQL and Airflow on a daily basis.\n\n"
    "What we expect\n"
    "- Python and SQL, at least 1 year of experience from work or serious projects\n"
    "- Basic understanding of cloud services; Azure is a plus\n"
    "- Good written and spoken English. Finnish is not required, but it is useful in customer meetings\n\n"
    "What we offer\n"
    "- Hybrid work, two office days per week in Helsinki\n"
    "- Mentoring from a senior engineer\n\n"
    "Apply by 15 December 2026 through our careers page."
)
TAMPERE_TEXT = (
    "Backend software developer – Example Software Oy, Tampere\n\n"
    "We are looking for a backend developer for our team in Tampere. You will work with Kotlin "
    "and Python every day and build APIs for our customers.\n\n"
    "What we expect\n"
    "- At least 2 years of backend development experience\n"
    "- Strong SQL; Docker is a plus\n"
    "- Fluent Finnish, because the team's working language is Finnish\n"
    "- English is enough to do the job\n\n"
    "The work is mostly at the office in Tampere. The application deadline is 10 December 2026."
)
CV = (
    "Ada Example, Helsinki.\n"
    "Junior data engineer with 2 years of project work.\n"
    "Skills: Python, SQL and Airflow.\n"
    "Languages: English good, Finnish basic.\n"
    "Experience: built retail data pipelines with Python and SQL at Example Labs Oy.\n"
    "Education: BSc Information Systems, Example University."
)


def _job(job_id: str, text: str, location: str) -> JobPosting:
    return JobPosting(
        id=job_id,
        source="example-board",
        url="https://example.invalid/jobs/1",
        language=Language.en,
        title="Example role",
        company="Example Oy",
        location=location,
        published_at=date(2026, 11, 18),
        deadline=date(2026, 12, 15),
        text=text,
        captured_at=WHEN,
    )


def _profile(**overrides) -> Profile:
    data = dict(
        id="profile-fake-ada",
        display_name="Ada Example",
        skills=("python", "sql", "airflow"),
        languages=(
            SpokenLanguage(name="english", level=Level.good),
            SpokenLanguage(name="finnish", level=Level.basic),
        ),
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
    data.update(overrides)
    return Profile(**data)


PYTHON_LINE = "- Python and SQL, at least 1 year of experience from work or serious projects"
ENGLISH_LINE = "Good written and spoken English."
FINNISH_LINE = "- Fluent Finnish, because the team's working language is Finnish"
HELSINKI_EVIDENCE = (
    Evidence(skill_requirement("python"), PYTHON_LINE),
    Evidence(skill_requirement("sql"), PYTHON_LINE),
    Evidence(skill_requirement("airflow"), "work with Python, SQL and Airflow on a daily basis."),
    Evidence("english", ENGLISH_LINE),
    Evidence("experience_years_min", PYTHON_LINE),
    Evidence("city", "Example Analytics Oy, Helsinki (hybrid)"),
)


def _helsinki_extraction() -> Extraction:
    return Extraction(
        job_id="job-a1abfcca01d0",
        skills_required=("python", "sql", "airflow"),
        skills_preferred=("azure",),
        finnish=LanguageNeed(Requirement.preferred, Level.unspecified),
        swedish=LanguageNeed(),
        english=LanguageNeed(Requirement.required, Level.good),
        experience_years_min=1,
        city="Helsinki",
        work_mode=WorkMode.hybrid,
        deadline=date(2026, 12, 15),
        evidence=HELSINKI_EVIDENCE,
    )


def _tampere_extraction() -> Extraction:
    return Extraction(
        job_id="job-f6c3dde722d5",
        skills_required=("kotlin", "python", "sql"),
        skills_preferred=("docker",),
        finnish=LanguageNeed(Requirement.required, Level.fluent),
        swedish=LanguageNeed(),
        english=LanguageNeed(Requirement.required, Level.good),
        experience_years_min=2,
        city="Tampere",
        work_mode=WorkMode.onsite,
        deadline=date(2026, 12, 10),
    )


def test_helsinki_posting_scores_above_the_threshold_for_ada():
    job = _job("job-a1abfcca01d0", HELSINKI_TEXT, "Helsinki")
    assessment = score_fit(job, _profile(), _helsinki_extraction())
    assert assessment.score is not None
    assert assessment.score >= FIT_THRESHOLD
    assert assessment.score == 100
    assert assessment.reasons
    for reason in assessment.reasons:
        assert reason.quote in job.text


def _missing_finnish_profile(**overrides) -> Profile:
    data = dict(
        skills=("python", "sql", "kotlin", "docker"),
        languages=(
            SpokenLanguage(name="english", level=Level.good),
            SpokenLanguage(name="finnish", level=Level.basic),
        ),
        years_experience=5,
        location="Tampere",
    )
    data.update(overrides)
    return _profile(**data)


def test_a_complete_match_quotes_every_requirement_and_has_no_warning():
    job = _job("job-a1abfcca01d0", HELSINKI_TEXT, "Helsinki")
    assessment = score_fit(job, _profile(), _helsinki_extraction())
    assert len(assessment.reasons) == len(HELSINKI_EVIDENCE)
    assert assessment.warnings == ()
    assert assessment.scoring_version == SCORING_VERSION
    assert assessment.breakdown == (
        ScorePart("Required skills", 50, 50),
        ScorePart("Required languages", 25, 25),
        ScorePart("Experience", 15, 15),
        ScorePart("Location", 10, 10),
    )


def test_missing_required_language_with_evidence_is_a_reason_and_is_capped():
    job = _job("job-f6c3dde722d5", TAMPERE_TEXT, "Tampere")
    extraction = replace(_tampere_extraction(), evidence=(Evidence("finnish", FINNISH_LINE),))
    assessment = score_fit(job, _missing_finnish_profile(), extraction)
    assert assessment.score == FIT_THRESHOLD - 1
    assert sum(part.points for part in assessment.breakdown) > assessment.score
    (language,) = assessment.reasons
    assert language.quote == FINNISH_LINE
    assert "finnish" in language.statement
    assert "missing" in language.statement
    assert not any("finnish" in warning for warning in assessment.warnings)


@pytest.mark.parametrize("quote", (None, "Finnish is mandatory for every employee."))
def test_missing_required_language_without_evidence_is_a_warning_and_is_capped(quote):
    job = _job("job-f6c3dde722d5", TAMPERE_TEXT, "Tampere")
    evidence = () if quote is None else (Evidence("finnish", quote),)
    extraction = replace(_tampere_extraction(), evidence=evidence)
    assessment = score_fit(job, _missing_finnish_profile(), extraction)
    assert assessment.score == FIT_THRESHOLD - 1
    assert assessment.reasons == ()
    (warning,) = [item for item in assessment.warnings if "finnish" in item]
    assert "stays below 60" in warning
    assert warning.endswith(NOT_BACKED)


def test_invented_evidence_is_dropped():
    job = _job("job-a1abfcca01d0", HELSINKI_TEXT, "Helsinki")
    invented = replace(
        _helsinki_extraction(),
        evidence=(
            Evidence(skill_requirement("python"), "Ten years of Python are essential."),
            Evidence("english", ENGLISH_LINE),
        ),
    )
    assessment = score_fit(job, _profile(), invented)
    assert [reason.quote for reason in assessment.reasons] == [ENGLISH_LINE]
    python = [item for item in assessment.warnings if "python" in item]
    assert python and python[0].endswith(NOT_BACKED)
    assert assessment.score == score_fit(job, _profile(), _helsinki_extraction()).score


def test_reason_quote_is_the_posting_wording_not_the_model_wording():
    job = _job("job-a1abfcca01d0", HELSINKI_TEXT, "Helsinki")
    loose = replace(
        _helsinki_extraction(),
        evidence=(Evidence("english", "GOOD   written and\nspoken english."),),
    )
    (reason,) = score_fit(job, _profile(), loose).reasons
    assert reason.quote == ENGLISH_LINE
    assert reason.quote in job.text


def test_a_posting_with_no_requirements_keeps_its_score_and_says_so():
    job = _job("job-a1abfcca01d0", HELSINKI_TEXT, "Helsinki")
    assessment = score_fit(job, _profile(), Extraction(job_id=job.id))
    assert assessment.score == 100
    assert assessment.reasons == ()
    assert assessment.warnings[0] == NO_REQUIREMENTS
    for part in ("skills count in full", "languages count in full", "experience counts in full",
                 "location counts in full"):
        assert any(part in warning for warning in assessment.warnings), part


@pytest.mark.parametrize(
    ("skills", "years", "location", "finnish", "extraction", "score"),
    (
        # everything matches
        (("python", "sql", "airflow"), 2, "Helsinki", None, {}, 100),
        # skills 50 * 1/3 = 17, language 25, years 0, location 0
        (("python",), 0, "Turku", None, {}, 42),
        # skills 50 * 2/3 = 33, language 25, years 15 * 1/2 = 7.5 -> 8, location 10
        (("python", "sql"), 1, "Helsinki", None, {"experience_years_min": 2}, 76),
        # one of two languages: 50 + 12.5 -> 12 + 15 + 10 = 87, capped at 59
        (("python", "sql", "airflow"), 2, "Helsinki", Level.fluent, {}, 59),
        # already under the cap: 0 + 0 + 15 + 0
        ((), 2, "Turku", Level.fluent, {"english": LanguageNeed()}, 15),
        # years 15 * 2/3 = 10
        (("python", "sql", "airflow"), 2, "Helsinki", None, {"experience_years_min": 3}, 95),
    ),
)
def test_scores_match_the_old_formula(skills, years, location, finnish, extraction, score):
    assert (SKILL_WEIGHT, LANGUAGE_WEIGHT, YEARS_WEIGHT, LOCATION_WEIGHT) == (50, 25, 15, 10)
    assert FIT_THRESHOLD == 60
    job = _job("job-a1abfcca01d0", HELSINKI_TEXT, "Helsinki")
    wanted = replace(_helsinki_extraction(), **extraction)
    if finnish is not None:
        wanted = replace(wanted, finnish=LanguageNeed(Requirement.required, finnish))
    profile = _profile(
        skills=skills,
        languages=(SpokenLanguage(name="english", level=Level.good),),
        years_experience=years,
        location=location,
    )
    assert score_fit(job, profile, wanted).score == score
    # Evidence explains the score; it never changes it.
    assert score_fit(job, profile, replace(wanted, evidence=())).score == score


def test_absent_required_language_stays_below_the_threshold():
    job = _job("job-f6c3dde722d5", TAMPERE_TEXT, "Tampere")
    profile = _profile(
        skills=("python", "sql", "kotlin"),
        languages=(SpokenLanguage(name="english", level=Level.fluent),),
        years_experience=5,
        location="Tampere",
    )
    assessment = score_fit(job, profile, _tampere_extraction())
    assert assessment.score is not None
    assert assessment.score < FIT_THRESHOLD


def test_remote_work_awards_location_points_without_a_city_match():
    job = _job("job-a1abfcca01d0", HELSINKI_TEXT, "Helsinki")
    extraction = Extraction(
        job_id=job.id,
        skills_required=("python",),
        english=LanguageNeed(Requirement.required, Level.good),
        experience_years_min=1,
        city="Tampere",
        work_mode=WorkMode.remote,
    )
    assessment = score_fit(job, _profile(location="Helsinki"), extraction)
    assert assessment.score == 100


def test_score_fit_does_not_need_an_llm():
    job = _job("job-a1abfcca01d0", HELSINKI_TEXT, "Helsinki")
    assessment = score_fit(job, _profile(), _helsinki_extraction())
    assert isinstance(assessment, FitAssessment)
