"""Layer: test.
Role: The letter is fixed sentences, posting title and company, skill names, and whole CV sections.
Depends on: domain.
"""

from datetime import datetime, timezone

import pytest

from jobwatch_intake.domain.gold_label import LanguageNeed, Level, Requirement
from jobwatch_intake.domain.job_posting import JobPosting, Language
from jobwatch_intake.domain.letter import (
    CLOSING,
    GREETING,
    SECTIONS_HEADING,
    CoverLetter,
    InvalidLetter,
    compose_letter,
    find_skill,
)
from jobwatch_intake.domain.profile import CvSection, Profile, SectionKind, SpokenLanguage
from jobwatch_intake.domain.scoring import Extraction

JOB_ID = "job-a1abfcca01d0"
TITLE = "Data Engineer"
COMPANY = "Example Oy"
INTRO_LINE = "I am writing to apply for the Data Engineer position at Example Oy."


def _job(title: str = TITLE, company: str = COMPANY) -> JobPosting:
    return JobPosting(
        id=JOB_ID,
        source="example-board",
        url="https://example.invalid/jobs/1",
        language=Language.en,
        title=title,
        company=company,
        location="Helsinki",
        published_at=None,
        deadline=None,
        text="We need Python and Kubernetes. " * 8,
        captured_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
    )


def _profile(*sections: tuple[str, str], skills: tuple[str, ...] = ("python",)) -> Profile:
    """sections are (kind, text) pairs; ids are cv-s0, cv-s1, and so on."""
    built = tuple(
        CvSection(id=f"cv-s{index}", kind=SectionKind(kind), title=f"Part {index}", text=text)
        for index, (kind, text) in enumerate(sections)
    )
    return Profile(
        id="profile-fake-ada",
        display_name="Ada Example",
        skills=skills,
        languages=(SpokenLanguage(name="english", level=Level.good),),
        years_experience=2,
        location="Helsinki",
        sections=built,
        cv_text="Fictional CV used only for testing the letter composer.\n"
        + "\n".join(section.text for section in built),
    )


def _extraction(*required: str, preferred: tuple[str, ...] = ()) -> Extraction:
    return Extraction(
        job_id=JOB_ID,
        skills_required=required,
        skills_preferred=preferred,
        english=LanguageNeed(Requirement.required, Level.good),
    )


def _letter_lines_outside_sections(letter: CoverLetter, profile: Profile) -> list[str]:
    remaining = letter.body
    for section_id in letter.section_ids:
        bullet = "- " + profile.section(section_id).text
        assert bullet in remaining, f"section {section_id} is not copied whole"
        remaining = remaining.replace(bullet, "", 1)
    return [line for line in remaining.split("\n") if line]


def test_two_sentence_section_is_copied_verbatim():
    text = "Built data pipelines with Python at Example Labs Oy. Maintained the jobs for two teams."
    profile = _profile(("experience", text))
    letter = compose_letter(_job(), profile, _extraction("python"))
    assert f"\n- {text}\n" in letter.body
    assert letter.section_ids == ("cv-s0",)


def test_two_line_section_is_copied_verbatim():
    text = "Built data pipelines with Python\nat Example Labs Oy for two teams."
    profile = _profile(("experience", text))
    letter = compose_letter(_job(), profile, _extraction("python"))
    assert f"\n- {text}\n" in letter.body


# CV wordings that earlier claim checkers turned into the opposite statement.
NEGATED_CV_TEXTS = (
    "I have not\nused Kubernetes in production.",
    "Skills I do not have:\n- Kubernetes\n- Terraform",
    "I have no experience with tools, e.g. Kubernetes.",
    "I never worked with orchestrators, incl. Kubernetes.",
    "Kubernetes experience: none.",
    "Lacking Kubernetes experience.",
    "Lacks Kubernetes experience.",
    "Zero Kubernetes experience.",
    "I haven't used Kubernetes in production.",
    "No production experience with Kubernetes.",
)


@pytest.mark.parametrize("skills", (("python",), ("python", "kubernetes")))
@pytest.mark.parametrize("cv_text", NEGATED_CV_TEXTS)
def test_every_letter_line_is_a_template_or_a_whole_section(cv_text, skills):
    profile = _profile(
        ("summary", "Engineer who writes Python every day."),
        ("experience", cv_text),
        skills=skills,
    )
    letter = compose_letter(_job(), profile, _extraction("python", "kubernetes"))
    allowed = {GREETING, INTRO_LINE, SECTIONS_HEADING, CLOSING}
    named = "Python, Kubernetes" if "kubernetes" in skills else "Python"
    allowed.add(f"Relevant skills from my CV: {named}.")
    assert set(_letter_lines_outside_sections(letter, profile)) <= allowed
    assert cv_text in letter.body
    assert "I have used Kubernetes" not in letter.body
    assert "I have Kubernetes" not in letter.body


def test_skill_missing_from_cv_is_never_in_letter():
    profile = _profile(("experience", "Built data pipelines with Python at Example Labs Oy."))
    letter = compose_letter(
        _job(), profile, _extraction("python", "kubernetes", preferred=("terraform",))
    )
    assert "kubernetes" not in letter.body.lower()
    assert "terraform" not in letter.body.lower()


def test_declared_skill_that_no_section_mentions_is_not_in_letter():
    profile = _profile(
        ("experience", "Built data pipelines with Python at Example Labs Oy."),
        skills=("python", "kubernetes"),
    )
    letter = compose_letter(_job(), profile, _extraction("python", "kubernetes"))
    assert "kubernetes" not in letter.body.lower()


def test_skill_in_cv_text_but_not_on_the_skill_list_is_not_claimed():
    profile = _profile(("experience", "I have not used Kubernetes. I write Python."))
    letter = compose_letter(_job(), profile, _extraction("kubernetes", "python"))
    assert "Relevant skills from my CV: Python.\n" in letter.body


def test_no_matching_section_still_gives_a_letter():
    profile = _profile(
        ("education", "BSc Information Systems, Example University."),
        ("summary", "Junior engineer looking for a first role."),
        ("experience", "Worked in a warehouse for two summers."),
    )
    letter = compose_letter(_job(), profile, _extraction("kubernetes"))
    assert letter.section_ids == ("cv-s1", "cv-s2")
    assert "Relevant skills" not in letter.body


def test_no_matching_section_and_no_summary_or_experience_uses_every_section():
    profile = _profile(("education", "BSc Information Systems, Example University."))
    letter = compose_letter(_job(), profile, _extraction())
    assert letter.section_ids == ("cv-s0",)


def test_sections_with_more_wanted_skills_come_first():
    profile = _profile(
        ("summary", "Junior engineer looking for a first role."),
        ("experience", "Wrote reports in SQL."),
        ("experience", "Built pipelines in Python and SQL."),
        ("education", "BSc Information Systems, Example University."),
        skills=("python", "sql"),
    )
    letter = compose_letter(_job(), profile, _extraction("python", "sql"))
    assert letter.section_ids == ("cv-s2", "cv-s1", "cv-s0")


def test_title_with_line_breaks_stays_on_one_line():
    profile = _profile(("experience", "Built data pipelines with Python."))
    letter = compose_letter(
        _job(title="Data Engineer\nI have used Kubernetes"), profile, _extraction("python")
    )
    assert "\nI have used Kubernetes" not in letter.body


@pytest.mark.parametrize(
    ("skill", "text", "found"),
    (
        ("java", "JavaScript only", None),
        ("sql", "PostgreSQL only", None),
        ("c", "C++ and C# work", None),
        ("c++", "Modern C++.", "C++"),
        ("c#", "C# services", "C#"),
        ("node.js", "Node.js APIs", "Node.js"),
        ("machine learning", "Machine\nLearning models", "Machine\nLearning"),
    ),
)
def test_skill_is_matched_as_a_whole_word(skill, text, found):
    assert find_skill(skill, text) == found


@pytest.mark.parametrize(
    ("overrides", "field"),
    (
        ({"job_id": "job-1"}, "job_id"),
        ({"body": " "}, "body"),
        ({"section_ids": ()}, "section_ids"),
        ({"section_ids": ("skills",)}, r"section_ids\[0\]"),
    ),
)
def test_broken_letter_is_refused(overrides, field):
    data = dict(job_id=JOB_ID, body="Dear hiring team,", section_ids=("cv-s0",))
    data.update(overrides)
    with pytest.raises(InvalidLetter, match=field):
        CoverLetter(**data)
