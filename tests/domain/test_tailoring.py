"""Layer: test.
Role: The CV is only cut between whole sentences or list items, and extra letter lines are seen.
Depends on: domain.
"""

import pytest

from jobwatch_intake.domain.profile import CvSection, SectionKind
from jobwatch_intake.domain.tailoring import section_units


def units(text: str) -> list[str]:
    return [u.text for u in section_units(CvSection("cv-x1", SectionKind.experience, "Work", text))]


@pytest.mark.parametrize(
    ("text", "expected"),
    (
        ("Built pipelines. Ran reports.", ["Built pipelines.", "Ran reports."]),
        ("- Built pipelines\n- Ran reports", ["Built pipelines", "Ran reports"]),
        # A wrapped line is one sentence.
        ("Built pipelines in\nAirflow for a team.", ["Built pipelines in Airflow for a team."]),
        # A list under a heading keeps the heading, which may say "not".
        ("Not yet used:\n- Kafka\n- Azure", ["Not yet used: - Kafka - Azure"]),
        # A sentence that leans on the one before stays with it.
        ("The team built Kafka. This was not my work.", ["The team built Kafka. This was not my work."]),
        ("Used tools, e.g. Airflow daily.", ["Used tools, e.g. Airflow daily."]),
    ),
)
def test_units_are_whole_sentences_or_items(text, expected):
    assert units(text) == expected


def test_a_line_the_cv_does_not_have_is_named(tmp_path):
    from jobwatch_intake.domain.tailoring import untraceable_lines
    from tests.application.letter_fixtures import job as make_job, profile as make_profile

    job, profile = make_job(), make_profile()
    body = (
        "Dear hiring team,\n\n- " + section_units(profile.sections[0])[0].text
        + "\n- I led 12 engineers.\nRelevant skills from my CV: Kubernetes.\n\nThank you."
    )
    assert untraceable_lines(body, job, profile) == (
        "- I led 12 engineers.",
        "Relevant skills from my CV: Kubernetes.",
    )
