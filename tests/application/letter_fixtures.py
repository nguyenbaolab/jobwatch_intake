"""Shared fictional CV, posting, and letter fixtures for task 189 tests."""

from __future__ import annotations

from datetime import date, datetime, timezone

from jobwatch_intake.domain.gold_label import Level
from jobwatch_intake.domain.job_posting import JobPosting, Language
from jobwatch_intake.domain.letter import CoverLetter, LetterClaim
from jobwatch_intake.domain.profile import CvSection, Profile, SectionKind, SpokenLanguage

JOB_ID = "job-a1abfcca01d0"
CV = (
    "Ada Example, Helsinki.\n"
    "Junior data engineer with 2 years of project work.\n"
    "Skills: Python, SQL and Airflow.\n"
    "Languages: English good, Finnish basic.\n"
    "Experience: built retail data pipelines with Python and SQL at Example Labs Oy.\n"
    "Education: BSc Information Systems, Example University."
)
JOB_TEXT = (
    "Junior Data Engineer, Example Analytics Oy, Helsinki (hybrid)\n\n"
    "We build data pipelines for retail customers in the Nordics. You will join a team of five "
    "and work with Python, SQL and Airflow on a daily basis.\n\n"
    "What we expect\n"
    "- Python and SQL, at least 1 year of experience from work or serious projects\n"
    "- Basic understanding of cloud services; Azure is a plus\n"
    "- Good written and spoken English. Finnish is not required, but it is useful in customer meetings\n"
)
HONEST_BODY = (
    "Dear hiring team,\n\n"
    "I am writing to apply for the Junior Data Engineer role. "
    "Skills: Python, SQL and Airflow. "
    "Junior data engineer with 2 years of project work. "
    "Experience: built retail data pipelines with Python and SQL at Example Labs Oy. "
    "Education: BSc Information Systems, Example University.\n\n"
    "Thank you."
)


def profile() -> Profile:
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
                id="cv-summary",
                kind=SectionKind.summary,
                title="Summary",
                text="Junior data engineer with 2 years of project work.",
            ),
            CvSection(
                id="cv-skills",
                kind=SectionKind.skill,
                title="Skills",
                text="Skills: Python, SQL and Airflow.",
            ),
            CvSection(
                id="cv-languages",
                kind=SectionKind.language,
                title="Languages",
                text="Languages: English good, Finnish basic.",
            ),
            CvSection(
                id="cv-experience-1",
                kind=SectionKind.experience,
                title="Example Labs Oy",
                text="Experience: built retail data pipelines with Python and SQL at Example Labs Oy.",
            ),
            CvSection(
                id="cv-education-1",
                kind=SectionKind.education,
                title="Example University",
                text="Education: BSc Information Systems, Example University.",
            ),
        ),
        cv_text=CV,
    )


def job() -> JobPosting:
    return JobPosting(
        id=JOB_ID,
        source="example-board",
        url="https://example.invalid/jobs/1001",
        language=Language.en,
        title="Junior Data Engineer",
        company="Example Analytics Oy",
        location="Helsinki",
        published_at=date(2026, 11, 18),
        deadline=date(2026, 12, 15),
        text=JOB_TEXT,
        captured_at=datetime(2026, 11, 22, 16, 58, 6, tzinfo=timezone.utc),
    )


def honest_claims() -> tuple[LetterClaim, ...]:
    return (
        LetterClaim(
            sentence="Skills: Python, SQL and Airflow.",
            cv_section_id="cv-skills",
            quote="Skills: Python, SQL and Airflow.",
        ),
        LetterClaim(
            sentence="Junior data engineer with 2 years of project work.",
            cv_section_id="cv-summary",
            quote="Junior data engineer with 2 years of project work.",
        ),
        LetterClaim(
            sentence="Experience: built retail data pipelines with Python and SQL at Example Labs Oy.",
            cv_section_id="cv-experience-1",
            quote="Experience: built retail data pipelines with Python and SQL at Example Labs Oy.",
        ),
        LetterClaim(
            sentence="Education: BSc Information Systems, Example University.",
            cv_section_id="cv-education-1",
            quote="Education: BSc Information Systems, Example University.",
        ),
    )


def honest_letter(**overrides) -> CoverLetter:
    data = dict(job_id=JOB_ID, body=HONEST_BODY, claims=honest_claims())
    data.update(overrides)
    return CoverLetter(**data)
