"""Layer: test.
Role: CV suggestions are three fixed kinds and never contain new CV text.
Depends on: domain.
"""

import pytest

from jobwatch_intake.domain.cv_advice import CvSuggestion, SuggestionKind, suggest_cv_changes
from jobwatch_intake.domain.letter import InvalidLetter
from jobwatch_intake.domain.scoring import Extraction
from tests.application.letter_fixtures import JOB_ID, extraction, profile


def test_suggestions_cover_the_three_kinds_and_leave_the_cv_unchanged():
    original = profile()
    before = (original.cv_text, original.sections)
    found = suggest_cv_changes(original, extraction())
    assert [(item.kind, item.section_id, item.skill) for item in found] == [
        (SuggestionKind.move_up, "cv-experience-1", None),
        (SuggestionKind.add_example, None, "airflow"),
        (SuggestionKind.missing_skill, None, "azure"),
    ]
    assert (original.cv_text, original.sections) == before


def test_missing_required_skill_is_advised_only_if_true():
    found = suggest_cv_changes(profile(), Extraction(job_id=JOB_ID, skills_required=("kubernetes",)))
    assert [item.kind for item in found] == [SuggestionKind.missing_skill]
    assert 'asks for "kubernetes"' in found[0].advice
    assert "only if it is true" in found[0].advice


def test_no_named_skills_gives_no_suggestions():
    assert suggest_cv_changes(profile(), Extraction(job_id=JOB_ID)) == ()


@pytest.mark.parametrize(
    ("kind", "extra", "field"),
    (
        (SuggestionKind.move_up, {}, "section_id"),
        (SuggestionKind.add_example, {}, "skill"),
        (SuggestionKind.missing_skill, {"skill": " "}, "skill"),
    ),
)
def test_suggestion_without_its_subject_is_refused(kind, extra, field):
    with pytest.raises(InvalidLetter, match=field):
        CvSuggestion(kind=kind, advice="Do it.", **extra)
