"""Layer: test.
Role: Each wrong cell gets one kind, and a missing posting counts once.
Depends on: domain.
"""

from datetime import date

from jobwatch_intake.domain import error_analysis as errors
from jobwatch_intake.domain.gold_label import GoldLabel
from jobwatch_intake.domain.scoring import Extraction

JOB = "job-000000000001"
GOLD = GoldLabel(JOB, "example", date(2027, 1, 1), ("python", "sql"), ("docker",))


def kind(field, prediction, gold_value=None, value=None):
    return errors.error_kind(field, GOLD, prediction, gold_value, value)


def test_kinds_of_single_values():
    prediction = Extraction(JOB)
    assert kind("city", prediction, None, "espoo") == errors.INVENTED
    assert kind("work_mode", prediction, "hybrid", "unspecified") == errors.MISSED
    assert kind("city", prediction, "espoo", "oulu") == errors.WRONG_VALUE
    assert kind("city", None, "espoo") == errors.NO_PREDICTION


def test_kinds_of_skill_lists():
    def skills(required, preferred=()):
        return kind("skills_required", Extraction(JOB, required, preferred))

    assert skills(("python", "sql", "docker")) == errors.WRONG_LIST
    assert skills(("python",), ("sql",)) == errors.WRONG_LIST
    assert skills(("python",)) == errors.SKILLS_MISSED
    assert skills(("python", "sql", "java")) == errors.SKILLS_ADDED
    assert skills(("python", "java")) == errors.SKILLS_BOTH


def test_most_common_errors_count_a_missing_posting_once():
    rows = [(JOB, "city", errors.NO_PREDICTION), (JOB, "deadline", errors.NO_PREDICTION)]
    rows += [("a", "city", errors.MISSED), ("b", "city", errors.MISSED), ("a", "deadline", errors.MISSED)]
    assert errors.most_common_errors(rows) == (
        ("city", errors.MISSED, 2),
        (errors.WHOLE_POSTING, errors.NO_PREDICTION, 1),
        ("deadline", errors.MISSED, 1),
    )
