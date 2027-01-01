"""Layer: domain.
Role: Name what kind of mistake a wrong cell is, and count the most frequent kinds.
Depends on: the standard library and domain.scoring.
"""

from __future__ import annotations

from collections import Counter
from typing import Optional, Sequence

from jobwatch_intake.domain.gold_label import GoldLabel
from jobwatch_intake.domain.scoring import SCORED_FIELDS, SKILL_FIELDS, Extraction

NO_PREDICTION = "no prediction"
INVENTED = "invented (the label is empty)"
MISSED = "missed (the prediction is empty)"
WRONG_VALUE = "wrong value"
WRONG_LIST = "skill in the other list"
SKILLS_MISSED = "skills missed"
SKILLS_ADDED = "skills added"
SKILLS_BOTH = "skills missed and added"
# A posting with no prediction is one mistake, not one for each of its fields.
WHOLE_POSTING = "(posting)"

_EMPTY = (None, "unspecified", "not_mentioned")


def _skills(record: GoldLabel | Extraction, field: str) -> set[str]:
    return {item.strip().lower() for item in getattr(record, field)}


def error_kind(
    field: str, gold: GoldLabel, prediction: Optional[Extraction], gold_value: object, value: object
) -> str:
    """The kind of one cell that score_pairs already judged wrong."""
    if prediction is None:
        return NO_PREDICTION
    if field in SKILL_FIELDS:
        other = next(name for name in SKILL_FIELDS if name != field)
        expected, found = _skills(gold, field), _skills(prediction, field)
        lacking, extra = expected - found, found - expected
        if extra <= _skills(gold, other) and lacking <= _skills(prediction, other):
            return WRONG_LIST
        if lacking and extra:
            return SKILLS_BOTH
        return SKILLS_MISSED if lacking else SKILLS_ADDED
    if gold_value in _EMPTY:
        return INVENTED
    if value in _EMPTY:
        return MISSED
    return WRONG_VALUE


def most_common_errors(
    errors: Sequence[tuple[str, str, str]], limit: int = 3
) -> tuple[tuple[str, str, int], ...]:
    """(field, kind, count) from (job_id, field, kind), most frequent first.

    Equal counts keep the field order of the score table, so the result does not change between runs.
    """
    seen: set[str] = set()
    counts: Counter[tuple[str, str]] = Counter()
    for job_id, field, kind in errors:
        if kind == NO_PREDICTION:
            if job_id in seen:
                continue
            seen.add(job_id)
            field = WHOLE_POSTING
        counts[(field, kind)] += 1
    order = (WHOLE_POSTING, *SCORED_FIELDS)
    ranked = sorted(counts.items(), key=lambda item: (-item[1], order.index(item[0][0]), item[0][1]))
    return tuple((field, kind, count) for (field, kind), count in ranked[:limit])
