"""Layer: adapters.outbound.
Role: The three fake extractors of EVAL_RULES section 8. They check the scorer, not a model.
Depends on: the standard library, application, and domain.

The two fakes that copy the answers are built from the labels on purpose. A real extractor is never
given a label; see PredictionSource.
"""

from __future__ import annotations

from typing import Sequence

from jobwatch_intake.application.ports import Predictions
from jobwatch_intake.domain.gold_label import GoldLabel
from jobwatch_intake.domain.scoring import Extraction


class EchoGoldExtractor:
    """Returns the gold fields. Anything below 100% is a joining or normalizing bug."""

    def __init__(self, labels: Sequence[GoldLabel]):
        self._labels = {label.job_id: label for label in labels}

    def predict(self, job_ids: Sequence[str]) -> Predictions:
        return Predictions(
            tuple(self._copy(self._labels[job_id]) for job_id in job_ids if job_id in self._labels)
        )

    def _copy(self, label: GoldLabel) -> Extraction:
        return Extraction(
            job_id=label.job_id,
            skills_required=label.skills_required,
            skills_preferred=label.skills_preferred,
            finnish=label.finnish,
            swedish=label.swedish,
            english=label.english,
            experience_years_min=label.experience_years_min,
            city=label.city,
            work_mode=label.work_mode,
            deadline=label.deadline,
        )


class ShuffledSkillsExtractor(EchoGoldExtractor):
    """Gold with each skill list reversed. It must score exactly like EchoGoldExtractor."""

    def _copy(self, label: GoldLabel) -> Extraction:
        copy = super()._copy(label)
        return Extraction(
            job_id=copy.job_id,
            skills_required=tuple(reversed(copy.skills_required)),
            skills_preferred=tuple(reversed(copy.skills_preferred)),
            finnish=copy.finnish,
            swedish=copy.swedish,
            english=copy.english,
            experience_years_min=copy.experience_years_min,
            city=copy.city,
            work_mode=copy.work_mode,
            deadline=copy.deadline,
        )


class EmptyExtractor:
    """Reports nothing for every posting. It must score 0 wherever the gold is not empty."""

    def predict(self, job_ids: Sequence[str]) -> Predictions:
        return Predictions(tuple(Extraction(job_id=job_id) for job_id in job_ids))
