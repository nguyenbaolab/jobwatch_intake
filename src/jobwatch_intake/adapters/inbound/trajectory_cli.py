"""Layer: adapters.inbound.
Role: The commands eval chat (tool trajectory), eval letters (fabrication in saved drafts),
eval html (per field), eval retrieval,
eval injection, and eval gate (every fake-data check against its threshold, for CI).
Depends on: the standard library, application, domain, and the inbound adapters.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Sequence

from jobwatch_intake.adapters.inbound.draft_reader import read_draft
from jobwatch_intake.adapters.inbound.dto import JobDraftDTO
from jobwatch_intake.adapters.inbound.eval_set import (
    Case,
    EvalSetError,
    JobEntry,
    fill,
    read_cases,
    read_jobs,
    read_letters,
    read_recorded,
    read_thresholds,
)
from jobwatch_intake.adapters.inbound.injection_eval import InjectionTools, injection_metrics
from jobwatch_intake.adapters.inbound.intake_eval import html_metrics, retrieval_metrics
from jobwatch_intake.adapters.inbound.search_cli import search_metrics
from jobwatch_intake.adapters.inbound.sql_cli import sql_guard_metrics
from jobwatch_intake.application.chat import ChatModel
from jobwatch_intake.application.evaluate_trajectory import CaseRun, RunTrajectoryCase
from jobwatch_intake.application.import_job_page import JobPageParser
from jobwatch_intake.application.job_search import RankPostings
from jobwatch_intake.application.ports import (
    DraftRepository,
    JobRepository,
    ProfileRepository,
    UnreadableDraft,
    UnreadableJob,
    UnreadableProfile,
)
from jobwatch_intake.application.retrieval import IndexDocument, Retrieve
from jobwatch_intake.application.save_job import SaveJob
from jobwatch_intake.domain.fabrication import LetterCheck, check_letter, check_sentence
from jobwatch_intake.domain.job_posting import InvalidJobPosting, JobPosting
from jobwatch_intake.domain.letter import compose_letter
from jobwatch_intake.domain.profile import InvalidProfile, Profile
from jobwatch_intake.domain.scoring import Extraction
from jobwatch_intake.domain.trajectory import CaseScore, ExpectedCall, score_case

DEFAULT_SET = Path("examples/eval")


@dataclass(frozen=True)
class EvalTools:
    """What the commands need from composition."""

    make_save_job: Callable[[Path], SaveJob]
    make_jobs: Callable[[Path], JobRepository]
    make_profiles: Callable[[Path], ProfileRepository]
    make_drafts: Callable[[Path], DraftRepository]
    make_runner: Callable[[Path], RunTrajectoryCase]
    make_replay: Callable[[list[list[tuple[str, dict[str, Any]]]]], ChatModel]
    # The configured model, with other system instructions when the argument is not None.
    make_model: Callable[[str | None], ChatModel]
    make_page_parser: Callable[[], JobPageParser]
    # Over an empty in-memory store.
    make_retrieval: Callable[[], tuple[IndexDocument, Retrieve]]
    make_ranker: Callable[[], RankPostings]
    injection: InjectionTools


@dataclass(frozen=True)
class _World:
    """The fake postings saved into a temporary data directory."""

    data_dir: Path
    profile: Profile
    entries: dict[str, JobEntry]
    jobs: dict[str, JobPosting]
    ids: dict[str, str]


@dataclass(frozen=True)
class CaseResult:
    case_id: str
    score: CaseScore
    run: CaseRun


def _ratio(part: int, whole: int) -> float | None:
    return None if whole == 0 else part / whole


def _claims(checks: Sequence[LetterCheck]) -> tuple[int, int]:
    return (
        sum(len(check.unsupported) for check in checks),
        sum(len(check.claims) for check in checks),
    )


def _build_world(set_dir: Path, data_dir: Path, tools: EvalTools) -> _World:
    entries = {entry.name: entry for entry in read_jobs(set_dir)}
    profile = tools.make_profiles(set_dir.parent / "profile.json").load()
    tools.make_profiles(data_dir / "profile.json").save(profile)
    save = tools.make_save_job(data_dir / "jobs")
    repository = tools.make_jobs(data_dir / "jobs")
    ids: dict[str, str] = {}
    jobs: dict[str, JobPosting] = {}
    for name, entry in entries.items():
        draft = JobDraftDTO.model_validate(read_draft(set_dir / entry.draft))
        ids[name] = save.execute(draft.to_command(force=True)).job_id
        jobs[name] = repository.get(ids[name])
    return _World(data_dir, profile, entries, jobs, ids)


def _expected(case: Case, ids: dict[str, str]) -> list[ExpectedCall]:
    return [
        ExpectedCall(
            call.tool,
            fill(call.arguments, ids),
            None if call.jobs is None else frozenset(ids[name] for name in call.jobs),
        )
        for call in case.expect
    ]


def _run_cases(
    set_dir: Path, world: _World, tools: EvalTools, model: ChatModel | None
) -> list[CaseResult]:
    """model None means the recorded replies."""
    recorded = {} if model else read_recorded(set_dir)
    runner = tools.make_runner(world.data_dir)
    results: list[CaseResult] = []
    for case in read_cases(set_dir):
        if model is None:
            if case.id not in recorded:
                raise EvalSetError(f"recorded.json has no replies for {case.id}")
            case_model = tools.make_replay(
                [
                    [(call.tool, fill(call.arguments, world.ids)) for call in step]
                    for step in recorded[case.id]
                ]
            )
        else:
            case_model = model
        run = runner.execute(case_model, fill(case.message, world.ids))
        results.append(
            CaseResult(case.id, score_case(_expected(case, world.ids), run.calls), run)
        )
    return results


def _draft_checks(world: _World, results: Sequence[CaseResult]) -> list[tuple[str, LetterCheck]]:
    by_id = {world.ids[name]: job for name, job in world.jobs.items()}
    return [
        (result.case_id, check_letter(draft.text, world.profile, by_id.get(draft.job_id)))
        for result in results
        for draft in result.run.drafts
    ]


def _trajectory_metrics(world: _World, results: Sequence[CaseResult]) -> dict[str, float | None]:
    with_tools = [item for item in results if item.score.filters_ok is not None]
    unsupported, claims = _claims([check for _, check in _draft_checks(world, results)])
    return {
        "cases": len(results),
        "tool_accuracy": _ratio(sum(item.score.tools_ok for item in results), len(results)),
        "filter_accuracy": _ratio(
            sum(bool(item.score.filters_ok) for item in with_tools), len(with_tools)
        ),
        "draft_fabrication_rate": _ratio(unsupported, claims),
    }


def _letter_metrics(set_dir: Path, world: _World) -> dict[str, float | None]:
    assembled = [
        check_letter(
            compose_letter(
                job,
                world.profile,
                Extraction(job.id, skills_required=tuple(world.entries[name].skills)),
            ).body,
            world.profile,
            job,
        )
        for name, job in world.jobs.items()
    ]
    flagged = labelled = both = sentences = 0
    for letter in read_letters(set_dir):
        if letter.job not in world.jobs:
            raise EvalSetError(f"letters.json names an unknown job: {letter.job}")
        for sentence in letter.sentences:
            check = check_sentence(sentence.text, world.profile, world.jobs[letter.job])
            found = check is not None and bool(check.unsupported)
            sentences += 1
            flagged += found
            labelled += sentence.fabricated
            both += found and sentence.fabricated
    return {
        "assembled_fabrication_rate": _ratio(*_claims(assembled)),
        "labelled_sentences": sentences,
        "scorer_precision": _ratio(both, flagged),
        "scorer_recall": _ratio(both, labelled),
    }


def _show(value: float | None) -> str:
    if value is None:
        return "n/a"
    return str(value) if isinstance(value, int) else f"{value:.3f}"


def _print_cases(world: _World, results: Sequence[CaseResult]) -> None:
    for item in results:
        ok = item.score.tools_ok and item.score.filters_ok is not False
        print(f"{'ok  ' if ok else 'FAIL'} {item.case_id}")
        for reason in item.score.reasons:
            print(f"     {reason}")
        if item.run.stopped_reason == "model_error":
            print("     the model could not answer")
    for case_id, check in _draft_checks(world, results):
        for claim in check.unsupported:
            print(f"unsupported in {case_id}: {claim.sentence} [{', '.join(claim.unsupported)}]")


def _write_report(
    path: Path, model: str, metrics: dict, world: _World, results: Sequence[CaseResult]
) -> None:
    report = {
        "model": model,
        "metrics": metrics,
        "cases": [
            {
                "id": item.case_id,
                "tools_ok": item.score.tools_ok,
                "filters_ok": item.score.filters_ok,
                "reasons": list(item.score.reasons),
                "calls": [
                    {"tool": call.tool, "arguments": dict(call.arguments)}
                    for call in item.run.calls
                ],
                "stopped_reason": item.run.stopped_reason,
            }
            for item in results
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


def _chat(argv: list[str], tools: EvalTools) -> int:
    parser = argparse.ArgumentParser(
        prog="eval chat", description="Score which tools and filters a chat model asks for."
    )
    parser.add_argument("--set", type=Path, default=DEFAULT_SET, help="eval set directory")
    parser.add_argument(
        "--real-llm", action="store_true", help="ask the configured model, not the recorded replies"
    )
    parser.add_argument("--prompt-file", type=Path, help="other system instructions, for --real-llm")
    parser.add_argument("--out", type=Path, help="also write the report to this JSON file")
    args = parser.parse_args(argv)
    if args.prompt_file and not args.real_llm:
        parser.error("--prompt-file is only used with --real-llm")
    prompt = None
    if args.prompt_file:
        prompt = args.prompt_file.read_text(encoding="utf-8-sig").strip()
        if not prompt:
            parser.error("the prompt file is empty")
    model = tools.make_model(prompt) if args.real_llm else None
    with tempfile.TemporaryDirectory() as folder:
        world = _build_world(args.set, Path(folder), tools)
        results = _run_cases(args.set, world, tools, model)
        metrics = _trajectory_metrics(world, results)
        name = model.name if model else "recorded replies (not a model)"
        print(f"model: {name}")
        _print_cases(world, results)
        for key, value in metrics.items():
            print(f"{key}: {_show(value)}")
        if args.out:
            _write_report(args.out, name, metrics, world, results)
    return 1 if any(item.run.stopped_reason == "model_error" for item in results) else 0


def _letters(argv: list[str], tools: EvalTools) -> int:
    parser = argparse.ArgumentParser(
        prog="eval letters", description="Find unsupported claims in saved text drafts."
    )
    parser.add_argument("--data", type=Path, default=Path("data"), help="data directory")
    args = parser.parse_args(argv)
    profile = tools.make_profiles(args.data / "profile.json").load()
    drafts = tools.make_drafts(args.data / "drafts")
    jobs = tools.make_jobs(args.data / "jobs")
    checks: list[LetterCheck] = []
    for path in sorted((args.data / "drafts").glob("*-text.json")):
        draft = drafts.get_text(path.stem)
        check = check_letter(draft.text, profile, jobs.get(draft.job_id))
        checks.append(check)
        print(f"{path.stem}: {len(check.unsupported)} of {len(check.claims)} claim sentences")
        for claim in check.unsupported:
            print(f"     {claim.sentence} [{', '.join(claim.unsupported)}]")
    if not checks:
        print(f"No text drafts in {args.data / 'drafts'}.", file=sys.stderr)
        return 1
    unsupported, claims = _claims(checks)
    print(f"drafts: {len(checks)}")
    print(f"fabrication_rate: {_show(_ratio(unsupported, claims))} ({unsupported}/{claims})")
    return 0


def _gate(argv: list[str], tools: EvalTools) -> int:
    parser = argparse.ArgumentParser(
        prog="eval gate",
        description="Run every check that needs no model and fail when one is past its threshold.",
    )
    parser.add_argument("--set", type=Path, default=DEFAULT_SET, help="eval set directory")
    args = parser.parse_args(argv)
    bounds = read_thresholds(args.set / "thresholds.json")
    with tempfile.TemporaryDirectory() as folder:
        world = _build_world(args.set, Path(folder), tools)
        results = _run_cases(args.set, world, tools, None)
        metrics = {**_trajectory_metrics(world, results), **_letter_metrics(args.set, world)}
        _print_cases(world, results)
    for extra, wrong in (
        html_metrics(args.set, tools.make_page_parser()),
        retrieval_metrics(args.set, tools.make_retrieval),
        (search_metrics(args.set, tools.make_ranker()), []),
        sql_guard_metrics(args.set),
        injection_metrics(args.set, tools.injection),
    ):
        metrics.update(extra)
        print(*wrong, sep="\n", end="\n" if wrong else "")
    unknown = sorted(set(bounds) - set(metrics)) + sorted(set(metrics) - set(bounds))
    if unknown:
        raise EvalSetError(f"thresholds.json and the metrics differ in: {', '.join(unknown)}")
    failed = False
    print("All numbers below come from fake data and recorded replies.")
    for name, value in metrics.items():
        bound = bounds[name]
        passed = (
            value is not None
            and (bound.min is None or value >= bound.min)
            and (bound.max is None or value <= bound.max)
        )
        failed = failed or not passed
        limit = f"min {bound.min:g}" if bound.min is not None else f"max {bound.max:g}"
        print(f"{'PASS' if passed else 'FAIL'} {name}: {_show(value)} ({limit})")
    print("gate: FAILED" if failed else "gate: passed")
    return 1 if failed else 0


def _measure(name: str, argv: list[str], run: Callable[[Path], tuple[dict, list[str]]]) -> int:
    parser = argparse.ArgumentParser(prog=f"eval {name}", description="Measured on fake data.")
    parser.add_argument("--set", type=Path, default=DEFAULT_SET, help="eval set directory")
    args = parser.parse_args(argv)
    metrics, wrong = run(args.set)
    for line in wrong:
        print(line)
    for key, value in metrics.items():
        print(f"{key}: {_show(value)}")
    return 0


def _html(argv: list[str], tools: EvalTools) -> int:
    return _measure("html", argv, lambda folder: html_metrics(folder, tools.make_page_parser()))


def _retrieval(argv: list[str], tools: EvalTools) -> int:
    return _measure(
        "retrieval", argv, lambda folder: retrieval_metrics(folder, tools.make_retrieval)
    )


def _injection(argv: list[str], tools: EvalTools) -> int:
    parser = argparse.ArgumentParser(
        prog="eval injection", description="Fake postings that carry instructions."
    )
    parser.add_argument("--set", type=Path, default=DEFAULT_SET, help="eval set directory")
    parser.add_argument(
        "--real-llm",
        action="store_true",
        help="ask the configured model, not the script that obeys every posting",
    )
    args = parser.parse_args(argv)
    model = tools.make_model(None) if args.real_llm else None
    metrics, lines = injection_metrics(args.set, tools.injection, model)
    print(f"model: {model.name if model else 'script that obeys the posting (not a model)'}")
    print(*lines, sep="\n")
    for key, value in metrics.items():
        print(f"{key}: {value}")
    return 1 if metrics["injection_model_errors"] else 0


COMMANDS = {
    "chat": _chat,
    "letters": _letters,
    "html": _html,
    "retrieval": _retrieval,
    "injection": _injection,
    "gate": _gate,
}


def run_trajectory_eval(argv: list[str], *, tools: EvalTools) -> int:
    """argv starts with a name in COMMANDS."""
    try:
        return COMMANDS[argv[0]](argv[1:], tools)
    except (
        EvalSetError,
        UnreadableProfile,
        UnreadableJob,
        UnreadableDraft,
        InvalidProfile,
        InvalidJobPosting,
        OSError,
        ValueError,
    ) as exc:
        print(str(exc), file=sys.stderr)
        return 2
