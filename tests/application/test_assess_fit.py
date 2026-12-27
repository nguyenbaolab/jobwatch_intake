"""Layer: test.
Role: Check pure fit scoring and the assessor that quotes the posting.
Depends on: application and domain.
"""

from datetime import date, datetime, timezone

from jobwatch_intake.application.assess_fit import FIT_THRESHOLD, AssessFit, score_fit
from jobwatch_intake.domain.fit import FitAssessment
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


class FixedExtractor:
    def __init__(self, extraction: Extraction) -> None:
        self._extraction = extraction
        self.calls = 0

    def extract(self, job: JobPosting) -> Extraction:
        self.calls += 1
        return self._extraction


def test_helsinki_posting_scores_above_the_threshold_for_ada():
    job = _job("job-a1abfcca01d0", HELSINKI_TEXT, "Helsinki")
    assessment = score_fit(job, _profile(), _helsinki_extraction())
    assert assessment.score is not None
    assert assessment.score >= FIT_THRESHOLD
    assert assessment.score == 100
    assert assessment.reasons
    for reason in assessment.reasons:
        assert (not reason.quote) or reason.quote in job.text


def test_missing_required_language_stays_below_the_threshold():
    job = _job("job-f6c3dde722d5", TAMPERE_TEXT, "Tampere")
    profile = _profile(
        skills=("python", "sql", "kotlin", "docker"),
        languages=(
            SpokenLanguage(name="english", level=Level.good),
            SpokenLanguage(name="finnish", level=Level.basic),
        ),
        years_experience=5,
        location="Tampere",
    )
    assessment = score_fit(job, profile, _tampere_extraction())
    assert assessment.score is not None
    assert assessment.score < FIT_THRESHOLD
    assert assessment.score <= 59
    statements = " ".join(reason.statement.lower() for reason in assessment.reasons)
    assert "finnish" in statements
    for reason in assessment.reasons:
        assert (not reason.quote) or reason.quote in job.text
    language = next(
        reason
        for reason in assessment.reasons
        if "required language is missing" in reason.statement.lower()
    )
    assert language.quote.lower() == "finnish"


def test_missing_language_without_matching_text_gives_no_quote():
    text = (
        "Etsimme ohjelmistokehittäjää tiimiimme Tampereelle. "
        "Työ on toimistolla Tampereella. Haku päättyy 10. joulukuuta 2026. "
        "Tarjoamme perehdytyksen ja mahdollisuuden työskennellä kokeneiden kollegoiden kanssa."
    )
    job = JobPosting(
        id="job-aaaaaaaaaaaa",
        source="example-board",
        url="https://example.invalid/jobs/fi",
        language=Language.fi,
        title="Ohjelmistokehittäjä",
        company="Example Oy",
        location="Tampere",
        published_at=date(2026, 11, 16),
        deadline=date(2026, 12, 10),
        text=text,
        captured_at=WHEN,
    )
    extraction = Extraction(
        job_id=job.id,
        skills_required=("python",),
        finnish=LanguageNeed(Requirement.required, Level.fluent),
        english=LanguageNeed(Requirement.not_mentioned, Level.unspecified),
        experience_years_min=1,
        city="Tampere",
        work_mode=WorkMode.onsite,
    )
    assessment = score_fit(job, _profile(), extraction)
    language = next(
        reason
        for reason in assessment.reasons
        if "required language is missing" in reason.statement.lower()
    )
    assert language.quote == ""
    assert "not found" in language.statement.lower()
    assert "Tampere" not in language.quote


def test_finnish_posting_language_quote_uses_the_finnish_word():
    text = (
        "Haemme ohjelmistokehittäjää. Tehtävä edellyttää suomen kielen taitoa. "
        "Työpaikka on Tampereella ja haku päättyy joulukuussa. "
        "Tarjoamme perehdytyksen ja mahdollisuuden työskennellä kokeneiden kollegoiden kanssa."
    )
    job = JobPosting(
        id="job-bbbbbbbbbbbb",
        source="example-board",
        url="https://example.invalid/jobs/fi2",
        language=Language.fi,
        title="Ohjelmistokehittäjä",
        company="Example Oy",
        location="Tampere",
        published_at=date(2026, 11, 16),
        deadline=date(2026, 12, 10),
        text=text,
        captured_at=WHEN,
    )
    extraction = Extraction(
        job_id=job.id,
        skills_required=("python",),
        finnish=LanguageNeed(Requirement.required, Level.fluent),
        experience_years_min=1,
        city="Tampere",
        work_mode=WorkMode.onsite,
    )
    assessment = score_fit(job, _profile(languages=(SpokenLanguage(name="english", level=Level.good),)), extraction)
    language = next(
        reason
        for reason in assessment.reasons
        if "required language is missing" in reason.statement.lower()
    )
    assert language.quote.lower() == "suomen"
    assert language.quote in job.text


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


def test_skill_language_years_and_location_weights_add_up():
    job = _job("job-a1abfcca01d0", HELSINKI_TEXT, "Helsinki")
    profile = _profile(
        skills=("python",),
        languages=(SpokenLanguage(name="english", level=Level.good),),
        years_experience=0,
        location="Turku",
    )
    assessment = score_fit(job, profile, _helsinki_extraction())
    # skills 50 * 1/3, language 25, years 0, location 0
    assert assessment.score == 17 + 25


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


def test_assessor_extracts_then_scores_and_quotes_the_posting():
    job = _job("job-a1abfcca01d0", HELSINKI_TEXT, "Helsinki")
    extractor = FixedExtractor(_helsinki_extraction())
    assessment = AssessFit(extractor).assess(job, _profile())
    assert extractor.calls == 1
    assert assessment.score == 100
    for reason in assessment.reasons:
        assert (not reason.quote) or reason.quote in job.text


def test_threshold_is_sixty():
    assert FIT_THRESHOLD == 60
