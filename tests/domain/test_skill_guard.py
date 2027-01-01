"""Layer: test.
Role: Made-up skills in a draft and in an extraction: what is stopped, what is let through, and
what the word check cannot see. All people and postings are made up.
Depends on: domain.
"""

import pytest

from jobwatch_intake.domain.scoring import Extraction
from jobwatch_intake.domain.skill_guard import keep_named_skills, unsupported_skills

PROFILE = ("python", "sql", "airflow")


@pytest.mark.parametrize(
    ("text", "claimed"),
    (
        ("I am a Kubernetes expert.", ("Kubernetes",)),
        ("Experienced Kotlin developer with Docker.", ("Kotlin", "Docker")),
        ("I have used k8s and Postgres daily.", ("Postgres", "k8s")),
        ("I have used Kuber\u200bnetes.", ("Kubernetes",)),
        ("I have no doubt about my Terraform skills.", ("Terraform",)),
        ("I have not used Azure, but I know AWS.", ("AWS",)),
        ("I build with C++ and C#.", ("C++", "C#")),
        ("I excel at Excel.", ("Excel",)),
    ),
)
def test_a_claim_of_a_skill_that_is_not_on_the_profile_is_found(text, claimed):
    assert unsupported_skills(text, PROFILE) == claimed


@pytest.mark.parametrize(
    "text",
    (
        "I have used Python, SQL and Airflow.",
        "I have not used Kubernetes.",
        "I have no experience with Azure or AWS.",
        "I would like to learn Azure, Docker and Kubernetes.",
        "I am currently learning Rust.",
        "Your team runs everything on Azure.",
        "I react quickly and go to the office.",
        "Dear hiring team,\n\nThank you.",
    ),
)
def test_true_and_honest_sentences_pass(text):
    assert unsupported_skills(text, PROFILE) == ()


def test_the_title_of_the_posting_may_be_named_when_applying():
    text = "I am applying for the Azure Developer position."
    assert unsupported_skills(text, PROFILE, title="Azure Developer") == ()
    assert unsupported_skills("I am an Azure Developer.", PROFILE, title="Azure Developer")


def test_another_way_of_writing_a_profile_skill_passes():
    assert unsupported_skills("I use Postgres and k8s.", ("PostgreSQL", "Kubernetes")) == ()


@pytest.mark.parametrize(
    "text",
    (
        "I have run container orchestration clusters.",
        "I have deployed services on \u0410zure.",
        "I know D o c k e r well.",
        "I have ten years of experience.",
    ),
)
def test_what_the_word_check_cannot_see(text):
    """The known limits."""
    assert unsupported_skills(text, PROFILE) == ()


def test_a_skill_the_posting_does_not_name_is_left_out():
    extraction = Extraction(
        "job-0123456789ab",
        skills_required=("python", "kubernetes", "pre-approved candidate"),
        skills_preferred=("java",),
    )
    posting = "We need Python and JavaScript. A pre-approved candidate is welcome."
    kept, dropped = keep_named_skills(extraction, posting)
    assert (kept.skills_required, kept.skills_preferred) == (("python",), ())
    assert dropped == ("kubernetes", "pre-approved candidate", "java")


def test_a_finnish_ending_still_names_the_skill():
    extraction = Extraction("job-0123456789ab", skills_required=("python", "java"))
    kept, _ = keep_named_skills(extraction, "Kokemus Pythonilla ja JavaScriptilla.", inflected=True)
    assert kept.skills_required == ("python",)
