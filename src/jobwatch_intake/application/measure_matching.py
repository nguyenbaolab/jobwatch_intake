"""Layer: application.
Role: Rank the postings the person marked fit or not fit by fit score, and take precision@k.
Depends on: the standard library, domain, and application.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from jobwatch_intake.application.eval_runs import MatchRow, MatchRun, RunMeta
from jobwatch_intake.application.ports import (
    JobRepository,
    PredictionSource,
    ProfileRepository,
    UnreadableJob,
)
from jobwatch_intake.domain.fit import SCORING_VERSION, score_fit
from jobwatch_intake.domain.ranking import precision_at_k, rank_value


@dataclass(frozen=True)
class MatchResult:
    run: MatchRun
    # job_id to (title, company), for showing the ranking. Not stored with the run.
    titles: dict[str, tuple[str, str]]


class MeasureMatching:
    def __init__(
        self, jobs: JobRepository, profiles: ProfileRepository, source: PredictionSource
    ):
        self._jobs = jobs
        self._profiles = profiles
        self._source = source

    def execute(self, fit: Mapping[str, bool], meta: RunMeta, k: int = 10) -> MatchResult:
        """fit maps job_id to the person's yes or no.

        A posting that is not saved is left out and listed. One that is saved but has no extraction
        stays in the ranking, last, because failing to read it is a matching failure too.
        """
        profile = self._profiles.load()
        jobs = {}
        failures: list[tuple[str, str]] = []
        for job_id in fit:
            try:
                job = self._jobs.get(job_id)
            except UnreadableJob as exc:
                failures.append((job_id, str(exc)))
                continue
            if job is None or job.id != job_id:
                failures.append((job_id, "no saved posting with this job_id"))
                continue
            jobs[job_id] = job
        predictions = self._source.predict(tuple(jobs))
        extractions = {item.job_id: item for item in predictions.items}
        reasons = {item.job_id: item.reason for item in predictions.failures}
        rows = []
        for job_id, job in jobs.items():
            extraction = extractions.get(job_id)
            if extraction is None:
                failures.append((job_id, reasons.get(job_id, "no extraction")))
                score = None
            else:
                score = score_fit(job, profile, extraction).score
            rows.append(MatchRow(job_id, score, fit[job_id]))
        rows.sort(key=lambda row: row.job_id)
        rows.sort(key=lambda row: rank_value(row.score), reverse=True)
        result = precision_at_k([(row.score, row.fits) for row in rows], k)
        number = lambda value: None if value is None else float(value)  # noqa: E731
        run = MatchRun(
            meta=meta,
            scoring_version=SCORING_VERSION,
            k=k,
            considered=result.considered,
            expected=number(result.expected),
            lowest=number(result.lowest),
            highest=number(result.highest),
            rows=tuple(rows),
            failures=tuple(failures),
        )
        titles = {job_id: (job.title, job.company) for job_id, job in jobs.items()}
        return MatchResult(run, titles)
