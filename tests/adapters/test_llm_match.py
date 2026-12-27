"""Layer: test.
Role: Check the summarize, extract, and fit adapters with a fake LLM.
Depends on: adapters, application, and domain.
"""

from datetime import date, datetime, timezone
from pathlib import Path

from jobwatch_intake.adapters.outbound.fake_llm import FakeLlm
from jobwatch_intake.adapters.outbound.fit_assessor import ExtractThenScoreAssessor
from jobwatch_intake.adapters.outbound.llm_extractor import LlmJobExtractor
from jobwatch_intake.adapters.outbound.llm_summarizer import LlmJobSummarizer
from jobwatch_intake.application.extract_requirements import parse_extraction
from jobwatch_intake.application.summarize_job import parse_summary
from jobwatch_intake.domain.gold_label import Level
from jobwatch_intake.domain.job_posting import JobPosting, Language
from jobwatch_intake.domain.profile import CvSection, Profile, SectionKind, SpokenLanguage

WHEN = datetime(2026, 11, 22, 16, 58, 6, tzinfo=timezone.utc)
EXAMPLES = Path(__file__).resolve().parents[2] / "examples" / "llm"
TEXT = (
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
CV = (
    "Ada Example, Helsinki.\n"
    "Junior data engineer with 2 years of project work.\n"
    "Skills: Python, SQL and Airflow.\n"
    "Languages: English good, Finnish basic.\n"
    "Experience: built retail data pipelines with Python and SQL at Example Labs Oy.\n"
    "Education: BSc Information Systems, Example University."
)


def _job() -> JobPosting:
    return JobPosting(
        id="job-a1abfcca01d0",
        source="example-board",
        url="https://example.invalid/jobs/1001",
        language=Language.en,
        title="Junior Data Engineer",
        company="Example Analytics Oy",
        location="Helsinki",
        published_at=date(2026, 11, 18),
        deadline=date(2026, 12, 15),
        text=TEXT,
        captured_at=WHEN,
    )


def _profile() -> Profile:
    return Profile(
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


def test_example_summary_and_extraction_files_are_valid():
    summary = (EXAMPLES / "summary-junior-data-engineer.txt").read_text(encoding="utf-8")
    extraction = (EXAMPLES / "extraction-junior-data-engineer.json").read_text(encoding="utf-8")
    parsed_summary = parse_summary(summary)
    parsed_extraction = parse_extraction("job-a1abfcca01d0", extraction)
    assert parsed_summary.count(".") == 4
    assert parsed_extraction.skills_required == ("python", "sql", "airflow")
    assert parsed_extraction.city == "Helsinki"


def test_llm_adapters_summarize_extract_and_score_without_the_network():
    summary_llm = FakeLlm(
        reply=(EXAMPLES / "summary-junior-data-engineer.txt").read_text(encoding="utf-8")
    )
    extract_llm = FakeLlm(
        reply=(EXAMPLES / "extraction-junior-data-engineer.json").read_text(encoding="utf-8")
    )
    job = _job()
    summary = LlmJobSummarizer(summary_llm).summarize(job)
    extractor = LlmJobExtractor(extract_llm)
    extraction = extractor.extract(job)
    assessment = ExtractThenScoreAssessor(extractor).assess(job, _profile())
    assert summary.job_id == job.id
    assert extraction.english.requirement.value == "required"
    assert assessment.score == 100
    for reason in assessment.reasons:
        assert reason.quote in job.text
