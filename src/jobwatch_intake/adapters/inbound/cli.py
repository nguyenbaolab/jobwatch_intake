"""Layer: adapters.inbound.
Role: Read command-line arguments, print messages, and return an exit code.
Depends on: the standard library, application, domain, and the inbound adapters.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Callable, Sequence

from pydantic import ValidationError

from jobwatch_intake.adapters.inbound.draft_reader import DraftError, read_draft
from jobwatch_intake.adapters.inbound.dto import JobDraftDTO
from jobwatch_intake.adapters.inbound.eval_cli import RunTools, next_label, read_prompt
from jobwatch_intake.adapters.inbound.gold_reader import (
    GoldReadError,
    check_gold_labels,
    read_gold_labels,
)
from jobwatch_intake.application.evaluate_extractor import (
    DuplicatePrediction,
    EvaluateExtractor,
    Evaluation,
)
from jobwatch_intake.application.eval_runs import build_eval_run
from jobwatch_intake.application.llm import LlmError
from jobwatch_intake.application.ports import (
    ApplicationRepository,
    JobRepository,
    PredictionSource,
    UnreadableJob,
    UnreadableProfile,
)
from jobwatch_intake.application.prepare_review import PrepareReview
from jobwatch_intake.application.save_job import SaveJob
from jobwatch_intake.application.tracker import JobNotFound
from jobwatch_intake.domain.application import ApplicationStatus, InvalidApplication
from jobwatch_intake.domain.gold_label import GoldLabel
from jobwatch_intake.domain.job_posting import JOB_ID_PATTERN, InvalidJobPosting
from jobwatch_intake.domain.profile import InvalidProfile

log = logging.getLogger("save_job")


def run(argv: list[str] | None, make_use_case: Callable[[Path], SaveJob]) -> int:
    parser = argparse.ArgumentParser(description="Save one job posting from a draft file.")
    parser.add_argument("draft", type=Path, help="path to the draft file")
    parser.add_argument("--out", type=Path, default=Path("data/jobs"), help="directory for the JSON files")
    parser.add_argument("--force", action="store_true", help="overwrite a posting that is already saved")
    parser.add_argument("--verbose", action="store_true", help="log each step for tracing")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="[%(name)s] %(message)s",
        stream=sys.stderr,
    )

    try:
        draft = read_draft(args.draft)
    except (OSError, UnicodeDecodeError, DraftError) as exc:
        print(f"Could not read the draft file: {exc}", file=sys.stderr)
        return 2

    try:
        dto = JobDraftDTO.model_validate(draft)
    except ValidationError as exc:
        _print_errors(_from_validation(exc))
        return 1

    try:
        result = make_use_case(args.out).execute(dto.to_command(force=args.force))
    except InvalidJobPosting as exc:
        _print_errors(exc.errors)
        return 1

    if result.status == "exists":
        print(f"Already saved, not written again: {result.path}  (use --force to overwrite)")
    else:
        print(f"Saved: {result.path}")
    return 0


def _from_validation(exc: ValidationError) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    for err in exc.errors():
        field = ".".join(str(part) for part in err["loc"]) or "(whole posting)"
        rows.append((field, str(err["msg"])))
    return rows


def _print_errors(errors: list[tuple[str, str]]) -> None:
    print(f"Invalid job posting ({len(errors)} errors):", file=sys.stderr)
    for field, message in errors:
        print(f"  - {field}: {message}", file=sys.stderr)


def run_eval(
    argv: list[str] | None,
    *,
    make_fake: Callable[[str, Sequence[GoldLabel]], PredictionSource],
    make_from_files: Callable[[Path], PredictionSource],
    make_from_llm: Callable[..., PredictionSource],
    tools: RunTools | None = None,
) -> int:
    parser = argparse.ArgumentParser(description="Score an extractor against gold labels.")
    parser.add_argument("--labels", type=Path, required=True, help="directory of gold-label JSON files")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--fake",
        choices=["gold", "empty", "shuffled"],
        help="an in-memory extractor that checks the scorer: gold copies the label, "
        "shuffled copies it with skills reversed, empty reports nothing",
    )
    source.add_argument("--predictions", type=Path, help="directory of <job_id>.json predictions")
    source.add_argument(
        "--extractor",
        choices=["llm"],
        help="run the model extractor on saved postings; needs --jobs",
    )
    parser.add_argument("--jobs", type=Path, help="directory of saved postings, for --extractor")
    parser.add_argument(
        "--prompt-file", type=Path, help="other extraction instructions, for --extractor"
    )
    parser.add_argument(
        "--runs",
        type=Path,
        help="where to save the run. Default: eval_runs beside the label directory. "
        "A --fake run is saved only when this is given",
    )
    parser.add_argument("--no-save", action="store_true", help="do not save the run")
    parser.add_argument("--name", default="", help="a word to remember this run by")
    args = parser.parse_args(argv)
    if args.prompt_file and not args.extractor:
        parser.error("--prompt-file is only used with --extractor")
    if args.extractor and args.jobs is None:
        parser.error("--extractor needs --jobs")
    if args.jobs is not None and not args.extractor:
        parser.error("--jobs is only used with --extractor")
    try:
        labels = read_gold_labels(args.labels)
    except GoldReadError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    for flag, directory in (("--predictions", args.predictions), ("--jobs", args.jobs)):
        if directory is None:
            continue
        if not directory.is_dir():
            print(f"{flag} directory does not exist: {directory}", file=sys.stderr)
            return 1
        if directory.resolve().is_relative_to(args.labels.resolve()):
            print(f"{flag} must not be the label directory or inside it.", file=sys.stderr)
            return 1
    try:
        prompt = read_prompt(args.prompt_file)
    except (OSError, ValueError) as exc:
        print(f"Could not read the prompt file: {_one_line(exc)}", file=sys.stderr)
        return 1
    if args.fake:
        kind, predictions = f"fake:{args.fake}", make_fake(args.fake, labels)
    elif args.predictions is not None:
        kind, predictions = "predictions", make_from_files(args.predictions)
    else:
        extra = () if prompt is None else (prompt,)
        kind, predictions = "llm", make_from_llm(args.jobs, *extra)
    try:
        result = EvaluateExtractor(predictions).execute(labels)
    except DuplicatePrediction as exc:
        print(str(exc), file=sys.stderr)
        return 1
    _print_report(_format_evaluation(result))
    if tools is not None and not args.no_save and (args.runs or not args.fake):
        meta = tools.meta(args.name, kind, prompt)
        store = tools.make_store(args.runs or args.labels.resolve().parent / "eval_runs")
        saved = store.save_eval(build_eval_run(meta, labels, result), result.predictions)
        _print_report(f"\nSaved run: {saved}")
    return 0


def run_labels(
    argv: list[str] | None, make_jobs: Callable[[Path], JobRepository] | None = None
) -> int:
    parser = argparse.ArgumentParser(prog="labels", description="Work with gold-label files.")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="check every label file in a directory")
    check.add_argument("directory", type=Path)
    new = commands.add_parser("next", help="show one unlabeled posting and write its empty label")
    new.add_argument("--jobs", type=Path, default=Path("data/jobs"))
    new.add_argument("--labels", type=Path, default=Path("data/labels"))
    args = parser.parse_args(argv)
    if args.command == "next":
        if make_jobs is None:
            parser.error("labels next is not available here")
        return next_label(args.jobs, args.labels, make_jobs(args.jobs))
    try:
        result = check_gold_labels(args.directory)
    except GoldReadError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if result.files == 0:
        print(f"No *.json label files in {args.directory}", file=sys.stderr)
        return 1
    if result.errors:
        for error in result.errors:
            print(f"  - {error}", file=sys.stderr)
        print(f"Checked {result.files} label files: {len(result.errors)} bad.", file=sys.stderr)
        return 1
    print(f"Checked {result.files} label files: all valid.")
    return 0


def run_prepare(
    argv: list[str] | None,
    *,
    make_prepare: Callable[[Path], PrepareReview],
    make_applications: Callable[[Path], ApplicationRepository],
) -> int:
    parser = argparse.ArgumentParser(
        prog="prepare",
        description="Prepare a review for one saved posting with your own CV and the model "
        "named by JOBWATCH_LLM_BASE_URL. Nothing is sent to an employer.",
    )
    parser.add_argument("job_id", help="id of a saved posting, job-xxxxxxxxxxxx")
    parser.add_argument(
        "--data", type=Path, required=True, help="directory with profile.json and jobs/"
    )
    args = parser.parse_args(argv)
    if JOB_ID_PATTERN.fullmatch(args.job_id) is None:
        print("job_id must look like job-0123456789ab.", file=sys.stderr)
        return 2
    try:
        packet = make_prepare(args.data).execute(args.job_id)
    except JobNotFound as exc:
        print(
            f"{exc} in {args.data / 'jobs'}. Save the posting there first: "
            f"python -m jobwatch_intake <draft file> --out {args.data / 'jobs'}",
            file=sys.stderr,
        )
        return 1
    except LlmError as exc:
        print(
            "The requirements could not be read from the posting, so no review was prepared: "
            f"{_one_line(exc)}",
            file=sys.stderr,
        )
        return 1
    except (UnreadableJob, UnreadableProfile, InvalidProfile, InvalidApplication) as exc:
        print(f"No review was prepared: {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"No review was prepared, check the settings: {_one_line(exc)}", file=sys.stderr)
        return 1
    application = make_applications(args.data).get(packet.application_id)
    if application is not None and application.status != ApplicationStatus.draft:
        print(
            f"{packet.application_id} is already {application.status.value}; "
            "its stored review was left unchanged."
        )
    else:
        print(f"Review ready for {packet.application_id}")
    if packet.summary is None:
        print(f"Missing summary: {_one_line(packet.summary_error)}")
    if packet.suggestions_error:
        print(f"Missing CV suggestions: {_one_line(packet.suggestions_error)}")
    data = f'"{args.data}"' if " " in str(args.data) else str(args.data)
    print(f"Open the screen: python -m jobwatch_intake review --data {data}")
    return 0


def _print_report(report: str) -> None:
    # A model can put characters into a value that the console cannot encode.
    encoding = sys.stdout.encoding or "utf-8"
    print(report.encode(encoding, "replace").decode(encoding))


def _one_line(value: object) -> str:
    """Model and file text for the report: one line, no control characters."""
    text = " ".join(str(value).split())
    return "".join(char if char.isprintable() else "?" for char in text)


def _format_evaluation(result: Evaluation) -> str:
    lines = [
        f"{'field':<24} {'n':>3} {'correct':>7} {'acc_all':>12} {'n_nonempty':>10} {'acc_gold_nonempty':>18}"
    ]
    for row in result.scores.fields:
        lines.append(
            f"{row.field:<24} {row.n:>3} {row.correct:>7} "
            f"{_ratio(row.correct, row.n):>12} {row.n_nonempty:>10} "
            f"{_ratio(row.correct_nonempty, row.n_nonempty):>18}"
        )
    lines.append("")
    lines.append("skills")
    for row in result.scores.skills:
        lines.append(
            f"{row.field:<24} precision {_ratio(row.tp, row.predicted)}"
            f"  recall {_ratio(row.tp, row.gold)}"
            f"  F1 {_ratio(2 * row.tp, row.predicted + row.gold)}"
        )
    lines.append("")
    lines.append("wrong cells")
    lines.append("job_id | field | gold | prediction")
    if result.scores.mismatches:
        for cell in result.scores.mismatches:
            lines.append(
                f"{cell.job_id} | {cell.field} | {_show(cell.gold)} | {_show(cell.prediction)}"
            )
    else:
        lines.append("(none)")
    lines.append("")
    lines.append("failed_predictions")
    if result.failures:
        lines.extend(f"{_one_line(item.job_id)}: {_one_line(item.reason)}" for item in result.failures)
    else:
        lines.append("(none)")
    lines.append("")
    lines.append("missing_predictions")
    lines.append(_ids(result.missing_predictions))
    lines.append("")
    lines.append("unlabeled_predictions")
    lines.append(_ids(result.unlabeled_predictions))
    return "\n".join(lines)


def _ratio(numerator: int, denominator: int) -> str:
    if denominator == 0:
        return "n/a"
    return f"{numerator}/{denominator} ({numerator / denominator:.2f})"


def _show(value: object) -> str:
    if value is None:
        return "null"
    return _one_line(getattr(value, "value", value))


def _ids(job_ids: tuple[str, ...]) -> str:
    if not job_ids:
        return "(none)"
    return "\n".join(job_ids)
