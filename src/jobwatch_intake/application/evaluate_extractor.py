"""Layer: application.
Role: Join gold labels with predictions and return the score report. Run a real extractor over saved postings.
Depends on: the standard library, domain, and the ports.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

from jobwatch_intake.application.llm import LlmError
from jobwatch_intake.application.ports import (
    JobExtractor,
    JobRepository,
    PredictionFailure,
    PredictionSource,
    Predictions,
    UnreadableJob,
)
from jobwatch_intake.domain.gold_label import GoldLabel
from jobwatch_intake.domain.scoring import Extraction, ScoreReport, score_pairs


class DuplicatePrediction(Exception):
    """The source returned the same job_id twice."""

    def __init__(self, job_id: str):
        self.job_id = job_id
        super().__init__(f"prediction job_id appears twice: {job_id}")


@dataclass(frozen=True)
class Evaluation:
    scores: ScoreReport
    missing_predictions: tuple[str, ...]
    unlabeled_predictions: tuple[str, ...]
    failures: tuple[PredictionFailure, ...] = ()
    # What was scored, so a run can be saved. Two evaluations with the same scores are equal.
    predictions: tuple[Extraction, ...] = field(default=(), compare=False)


class EvaluateExtractor:
    def __init__(self, source: PredictionSource):
        self._source = source

    def execute(self, labels: Sequence[GoldLabel]) -> Evaluation:
        predictions = self._source.predict(tuple(label.job_id for label in labels))
        by_id: dict[str, Extraction] = {}
        for item in predictions.items:
            if item.job_id in by_id:
                raise DuplicatePrediction(item.job_id)
            by_id[item.job_id] = item
        gold_ids = {label.job_id for label in labels}
        missing = tuple(label.job_id for label in labels if label.job_id not in by_id)
        unlabeled = tuple(job_id for job_id in by_id if job_id not in gold_ids)
        pairs = [(label, by_id.get(label.job_id)) for label in labels]
        return Evaluation(
            scores=score_pairs(pairs),
            missing_predictions=missing,
            unlabeled_predictions=unlabeled,
            failures=predictions.failures,
            predictions=tuple(by_id.values()),
        )


class ExtractorPredictions:
    """Predictions from an extractor reading saved postings. One failure does not stop the rest."""

    def __init__(self, jobs: JobRepository, extractor: JobExtractor):
        self._jobs = jobs
        self._extractor = extractor

    def predict(self, job_ids: Sequence[str]) -> Predictions:
        items: list[Extraction] = []
        failures: list[PredictionFailure] = []
        for job_id in job_ids:
            try:
                job = self._jobs.get(job_id)
                if job is None:
                    failures.append(PredictionFailure(job_id, "no saved posting with this job_id"))
                elif job.id != job_id:
                    failures.append(PredictionFailure(job_id, f"the saved posting says it is {job.id}"))
                else:
                    items.append(self._extractor.extract(job))
            except (UnreadableJob, LlmError) as exc:
                failures.append(PredictionFailure(job_id, str(exc)))
        return Predictions(tuple(items), tuple(failures))
