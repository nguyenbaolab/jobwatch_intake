"""Layer: adapters.inbound.
Role: The commands around eval: errors, compare, review, prompt, match, fit-labels, labels next.
Depends on: the standard library, application, domain, and the inbound adapters.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from jobwatch_intake.adapters.inbound.eval_text import (
    errors_of,
    format_compare,
    format_errors,
    format_review,
    one_line,
)
from jobwatch_intake.adapters.inbound.fit_labels import (
    FitLabelError,
    read_fit_labels,
    write_fit_template,
)
from jobwatch_intake.adapters.inbound.gold_reader import GoldReadError, read_gold_labels
from jobwatch_intake.application.eval_runs import RunMeta, RunStore, UnreadableRun
from jobwatch_intake.application.measure_matching import MatchResult, MeasureMatching
from jobwatch_intake.application.ports import (
    Clock,
    JobRepository,
    PredictionSource,
    UnreadableProfile,
)
from jobwatch_intake.domain.gold_label import GoldLabel
from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.profile import InvalidProfile

REPORTS = ("errors", "compare", "review", "prompt")


@dataclass(frozen=True)
class RunTools:
    """What the commands need to save and read runs."""

    make_store: Callable[[Path], RunStore]
    model_name: Callable[[], str]
    default_prompt: str
    clock: Clock

    def meta(self, name: str, source: str, prompt: str | None) -> RunMeta:
        """prompt is the text of --prompt-file. The model and prompt matter only for the model."""
        called = source == "llm"
        version = ""
        if called:
            version = (
                "default"
                if prompt is None
                else "file:" + hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:12]
            )
        return RunMeta(
            created_at=self.clock.now().isoformat(),
            name=name,
            source=source,
            model=self.model_name() if called else "",
            prompt=version,
        )


def read_prompt(path: Path | None) -> str | None:
    """None means the built-in instructions. Raise OSError or ValueError."""
    if path is None:
        return None
    text = path.read_text(encoding="utf-8-sig")
    if not text.strip():
        raise ValueError(f"{path} is empty")
    return text


def _print(report: str) -> None:
    encoding = sys.stdout.encoding or "utf-8"
    print(report.encode(encoding, "replace").decode(encoding))


def _fail(message: object) -> int:
    print(one_line(message), file=sys.stderr)
    return 1


def run_eval_report(
    argv: list[str], *, tools: RunTools, make_jobs: Callable[[Path], JobRepository]
) -> int:
    parser = argparse.ArgumentParser(prog="eval", description="Read saved eval runs.")
    commands = parser.add_subparsers(dest="command", required=True)
    errors = commands.add_parser("errors", help="show the wrong cells of one run")
    errors.add_argument("run", help="a run directory")
    errors.add_argument("--field", default="", help="only this field")
    errors.add_argument("--kind", default="", help="only kinds that contain this word")
    errors.add_argument("--jobs", type=Path, help="saved postings, to show title and company")
    errors.add_argument("--text", action="store_true", help="with --jobs, show the posting text")
    compare = commands.add_parser("compare", help="before and after table")
    compare.add_argument("before")
    compare.add_argument("after")
    compare.add_argument("--match-before", help="a *.match.json file")
    compare.add_argument("--match-after", help="a *.match.json file")
    review = commands.add_parser("review", help="the review table of one run")
    review.add_argument("run")
    review.add_argument("--match", help="a *.match.json file, for precision@10")
    commands.add_parser("prompt", help="print the built-in extraction instructions")
    args = parser.parse_args(argv)
    if args.command == "prompt":
        _print(tools.default_prompt.rstrip("\n"))
        return 0
    store = tools.make_store(Path("."))
    try:
        if args.command == "compare":
            _print(
                format_compare(
                    store.load_eval(args.before),
                    store.load_eval(args.after),
                    store.load_match(args.match_before) if args.match_before else None,
                    store.load_match(args.match_after) if args.match_after else None,
                )
            )
            return 0
        run = store.load_eval(args.run)
        if args.command == "review":
            _print(format_review(run, store.load_match(args.match) if args.match else None))
            return 0
    except UnreadableRun as exc:
        return _fail(exc)
    known = {row.field for row in run.fields}
    if args.field and args.field not in known:
        return _fail(f"unknown field. Fields: {', '.join(row.field for row in run.fields)}")
    wrong = errors_of(run, args.field, args.kind)
    postings: dict[str, tuple[str, str]] = {}
    if args.jobs is not None:
        repository = make_jobs(args.jobs)
        saved = {job.id: job for job in repository.list_all()}
        postings = {
            job_id: (f"{job.title} | {job.company}", job.text if args.text else "")
            for job_id, job in saved.items()
        }
    _print(format_errors(run, wrong, postings))
    return 0


def run_match(
    argv: list[str] | None,
    *,
    tools: RunTools,
    make_matching: Callable[[Path, PredictionSource], MeasureMatching],
    make_from_files: Callable[[Path], PredictionSource],
    make_from_llm: Callable[..., PredictionSource],
    make_from_labels: Callable[[list[GoldLabel]], PredictionSource],
) -> int:
    parser = argparse.ArgumentParser(
        prog="match",
        description="precision@k of the fit score against your own fit / not fit answers.",
    )
    parser.add_argument("--data", type=Path, default=Path("data"), help="jobs/ and profile.json")
    parser.add_argument("--fit", type=Path, required=True, help="the filled CSV of fit-labels")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--predictions", type=Path, help="predictions directory of an eval run")
    source.add_argument("--extractor", choices=["llm"], help="read the postings with the model")
    source.add_argument(
        "--from-labels",
        type=Path,
        help="use gold labels as the extraction, to measure the score formula alone",
    )
    parser.add_argument("--prompt-file", type=Path, help="with --extractor llm")
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--runs", type=Path, help="where to save. Default: <data>/eval_runs")
    parser.add_argument("--no-save", action="store_true")
    parser.add_argument("--name", default="", help="a word to remember this run by")
    args = parser.parse_args(argv)
    if args.k < 1:
        parser.error("--k must be 1 or more")
    if args.prompt_file and not args.extractor:
        parser.error("--prompt-file is only used with --extractor")
    try:
        answers, empty = read_fit_labels(args.fit)
        prompt = read_prompt(args.prompt_file)
        if args.predictions is not None:
            if not args.predictions.is_dir():
                return _fail(f"--predictions directory does not exist: {args.predictions}")
            kind, predictions = "predictions", make_from_files(args.predictions)
        elif args.from_labels is not None:
            labels = read_gold_labels(args.from_labels)
            kind, predictions = "labels", make_from_labels(labels)
        else:
            kind = "llm"
            extra = () if prompt is None else (prompt,)
            predictions = make_from_llm(args.data / "jobs", *extra)
        if not answers:
            return _fail(f"{args.fit} has no yes or no yet")
        result = make_matching(args.data, predictions).execute(
            answers, tools.meta(args.name, kind, prompt), args.k
        )
    except (FitLabelError, GoldReadError, UnreadableProfile, InvalidProfile) as exc:
        return _fail(exc)
    except (OSError, ValueError) as exc:
        return _fail(f"could not read the prompt file: {exc}")
    _print(_format_match(result, empty))
    if not args.no_save:
        print(f"Saved: {tools.make_store(args.runs or args.data / 'eval_runs').save_match(result.run)}")
    return 0


def _format_match(result: MatchResult, empty: int) -> str:
    run = result.run
    fitting = sum(row.fits for row in run.rows)
    lines = [
        f"ranked {len(run.rows)} postings, {fitting} marked fit; {empty} row(s) not answered yet",
        "",
        "rank | score | fit | job_id | title | company",
    ]
    for number, row in enumerate(run.rows[: run.k], start=1):
        title, company = result.titles.get(row.job_id, ("", ""))
        score = "none" if row.score is None else str(row.score)
        lines.append(
            f"{number:>4} | {score:>5} | {'yes' if row.fits else 'no ':<3} | {row.job_id} | "
            f"{one_line(title)} | {one_line(company)}"
        )
    lines.append("")
    if run.expected is None:
        lines.append(f"precision@{run.k}: n/a")
    else:
        lines.append(
            f"precision@{run.k}: {run.expected:.2f}"
            f" (over tied scores: {run.lowest:.2f} to {run.highest:.2f})"
        )
        if run.considered < run.k:
            lines.append(f"Only {run.considered} postings, so this is precision@{run.considered}.")
        lines.append(f"Picking at random would give about {fitting / len(run.rows):.2f}.")
    for job_id, why in run.failures:
        lines.append(f"{one_line(job_id)}: {one_line(why)}")
    return "\n".join(lines)


def run_fit_labels(argv: list[str] | None, *, make_jobs: Callable[[Path], JobRepository]) -> int:
    parser = argparse.ArgumentParser(prog="fit-labels", description="The fit / not fit sheet.")
    commands = parser.add_subparsers(dest="command", required=True)
    new = commands.add_parser("new", help="write an empty sheet for a random sample of postings")
    new.add_argument("--jobs", type=Path, default=Path("data/jobs"))
    new.add_argument("--out", type=Path, default=Path("data/fit_labels.csv"))
    new.add_argument("--count", type=int, default=50)
    new.add_argument("--seed", type=int, default=1)
    args = parser.parse_args(argv)
    if args.count < 1:
        parser.error("--count must be 1 or more")
    jobs = make_jobs(args.jobs).list_all()
    if not jobs:
        return _fail(f"no saved postings in {args.jobs}")
    try:
        written = write_fit_template(args.out, jobs, args.count, args.seed)
    except (FitLabelError, OSError) as exc:
        return _fail(exc)
    print(f"Wrote {written} rows to {args.out}. Fill the fit column with yes or no.")
    return 0


def _label_template(job: JobPosting) -> str:
    """Every field at its empty value. labeler and labeled_at are empty, so it does not pass the
    label check until a person has filled them in."""
    language = {"requirement": "not_mentioned", "level": "unspecified"}
    return json.dumps(
        {
            "job_id": job.id,
            "labeler": "",
            "labeled_at": None,
            "skills_required": [],
            "skills_preferred": [],
            "finnish": language,
            "swedish": language,
            "english": language,
            "experience_years_min": None,
            "city": None,
            "work_mode": "unspecified",
            "deadline": None,
            "notes": "",
        },
        indent=2,
    ) + "\n"


def next_label(jobs_dir: Path, labels_dir: Path, jobs: JobRepository) -> int:
    """Show one posting that has no label file yet and write its empty label."""
    saved = sorted(jobs.list_all(), key=lambda job: (job.captured_at, job.id))
    waiting = [job for job in saved if not (labels_dir / f"{job.id}.json").exists()]
    if not waiting:
        print(f"Every posting in {jobs_dir} has a label file ({len(saved)}).")
        return 0
    job = waiting[0]
    target = labels_dir / f"{job.id}.json"
    try:
        labels_dir.mkdir(parents=True, exist_ok=True)
        with target.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(_label_template(job))
    except OSError as exc:
        return _fail(f"could not write {target}: {exc}")
    text = "".join(char if char.isprintable() or char == "\n" else " " for char in job.text)
    _print(
        f"{len(saved) - len(waiting) + 1} of {len(saved)}: {one_line(job.title)} | "
        f"{one_line(job.company)}\n\n{text}\n\nFill in {target} (docs/LABELING.md), "
        "including labeler and labeled_at."
    )
    return 0
