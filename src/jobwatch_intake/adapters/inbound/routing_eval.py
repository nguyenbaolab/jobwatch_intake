"""Layer: adapters.inbound.
Role: eval routing: compare the small model, the large model, and the routed mix on one label set.
Depends on: the standard library, application, domain, and the inbound adapters.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Callable, Sequence

from jobwatch_intake.adapters.inbound.gold_reader import GoldReadError, read_gold_labels
from jobwatch_intake.application.ports import JobRepository, PredictionSource, Predictions
from jobwatch_intake.domain.gold_label import GoldLabel
from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.routing import SMALL, extraction_tier
from jobwatch_intake.domain.scoring import Extraction, ScoreReport, score_pairs


def routed(
    jobs: dict[str, JobPosting], small: Predictions, large: Predictions
) -> tuple[Predictions, int]:
    """What the router would have kept, and how many postings reached the large model.

    A posting the small model gave nothing for goes to the large one, as in the app.
    """
    small_by_id = {item.job_id: item for item in small.items}
    large_by_id = {item.job_id: item for item in large.items}
    picked: list[Extraction] = []
    to_large = 0
    for job_id, job in jobs.items():
        item = small_by_id.get(job_id) if extraction_tier(job) == SMALL else None
        if item is None:
            to_large += 1
            item = large_by_id.get(job_id)
        if item is not None:
            picked.append(item)
    return Predictions(tuple(picked)), to_large


def _score(labels: Sequence[GoldLabel], predictions: Predictions) -> ScoreReport:
    by_id = {item.job_id: item for item in predictions.items}
    return score_pairs([(label, by_id.get(label.job_id)) for label in labels])


def _number(value: object) -> str:
    return "n/a" if value is None else f"{float(value):.3f}"


def format_routing(reports: Sequence[ScoreReport], postings: int, to_large: int) -> str:
    lines = ["field | small | large | routed"]
    for rows in zip(*(report.fields for report in reports)):
        lines.append(" | ".join([rows[0].field, *(_number(row.acc_all()) for row in rows)]))
    for rows in zip(*(report.skills for report in reports)):
        for name in ("precision", "recall"):
            values = (_number(getattr(row, name)()) for row in rows)
            lines.append(" | ".join([f"{rows[0].field} {name}", *values]))
    cells = [sum(row.correct for row in report.fields) for report in reports]
    total = sum(row.n for row in reports[0].fields)
    lines.append("all cells right | " + " | ".join(f"{right}/{total}" for right in cells))
    lines.append(f"postings the router sends to the large model: {to_large} of {postings}")
    return "\n".join(lines)


def run_routing_eval(
    argv: list[str],
    *,
    make_jobs: Callable[[Path], JobRepository],
    make_from_files: Callable[[Path], PredictionSource],
    make_from_models: Callable[[Path], tuple[PredictionSource, PredictionSource]],
    make_fake: Callable[[str, Sequence[GoldLabel]], PredictionSource],
) -> int:
    parser = argparse.ArgumentParser(
        prog="eval routing", description="Small model, large model, and routed, on one label set."
    )
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--jobs", type=Path, required=True, help="the saved postings of the labels")
    parser.add_argument("--small", type=Path, help="predictions of the small model")
    parser.add_argument("--large", type=Path, help="predictions of the large model")
    parser.add_argument("--real-llm", action="store_true", help="call both models now")
    parser.add_argument(
        "--fake", action="store_true", help="checks the command: small is empty, large is the label"
    )
    args = parser.parse_args(argv)
    files = args.small is not None and args.large is not None
    if (args.small is None) != (args.large is None) or files + args.real_llm + args.fake != 1:
        parser.error("give one of: --small DIR --large DIR, --real-llm, or --fake")
    try:
        labels = read_gold_labels(args.labels)
        repository = make_jobs(args.jobs)
        jobs = {}
        for label in labels:
            job = repository.get(label.job_id)
            if job is None:
                print(f"{label.job_id} has a label and no saved posting in {args.jobs}",
                      file=sys.stderr)
                return 1
            jobs[label.job_id] = job
        if args.fake:
            small, large = make_fake("empty", labels), make_fake("gold", labels)
        elif args.real_llm:
            small, large = make_from_models(args.jobs)
        else:
            for directory in (args.small, args.large):
                if not directory.is_dir():
                    print(f"{directory} is not a directory", file=sys.stderr)
                    return 1
            small, large = make_from_files(args.small), make_from_files(args.large)
        of_small = small.predict(list(jobs))
        of_large = large.predict(list(jobs))
    except (GoldReadError, OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    mixed, to_large = routed(jobs, of_small, of_large)
    reports = [_score(labels, item) for item in (of_small, of_large, mixed)]
    print(format_routing(reports, len(jobs), to_large))
    for name, predictions in (("small", of_small), ("large", of_large)):
        for failure in predictions.failures:
            print(f"{name} {failure.job_id}: {failure.reason}")
    if args.fake:
        print("These numbers only show that the command works. No model was called.")
    return 0
