"""Layer: adapters.inbound.
Role: The command eval frameworks: the same eval sets through the code written by hand and through
the framework that replaces it. Chat: the plain loop and the LangGraph graph, on the labelled
messages and the injection attacks. Extraction: llm_extractor and the Pydantic AI port, on the
gold labels and on fake replies that must be accepted or refused.

All replies are recorded or written by hand, so no number here says anything about a model. Time
is the adapter's own overhead: the model answers at once.
Depends on: the standard library, application, domain, and the inbound adapters.
"""

from __future__ import annotations

import argparse
import ast
import json
import statistics
import tempfile
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Sequence

from jobwatch_intake.adapters.inbound.eval_set import EvalSetError, read_extraction_cases
from jobwatch_intake.adapters.inbound.gold_reader import read_gold_labels
from jobwatch_intake.adapters.inbound.injection_eval import injection_metrics
from jobwatch_intake.adapters.inbound.trajectory_cli import (
    DEFAULT_SET,
    EvalTools,
    _build_world,
    _run_cases,
    _trajectory_metrics,
)
from jobwatch_intake.application.llm import LlmError
from jobwatch_intake.application.ports import JobExtractor
from jobwatch_intake.domain.scoring import Extraction, score_pairs

ENGINES = ("loop", "langgraph")
EXTRACTORS = ("hand-written", "pydantic-ai")
PACKAGE = Path(__file__).resolve().parents[2]
# What each side needs for the same job. The shared rules are in neither list.
CODE = {
    "chat: plain loop": (("application/chat.py", "execute"),),
    "chat: LangGraph": (("adapters/outbound/langgraph_chat.py", ""),),
    "extraction: hand-written": (
        ("adapters/outbound/llm_extractor.py", ""),
        ("adapters/outbound/llm_prompt.py", "ask"),
        ("adapters/outbound/llm_json.py", ""),
        ("adapters/outbound/openai_llm.py", "complete"),
    ),
    "extraction: Pydantic AI": (("adapters/outbound/pydantic_ai_extractor.py", ""),),
}


@dataclass(frozen=True)
class FrameworkTools:
    """What the command needs from composition."""

    base: EvalTools
    # The eval tools with the chat run by this engine.
    with_engine: Callable[[str], EvalTools]
    # An extractor whose model gives these replies in order; each request body goes to the list.
    make_extractor: Callable[[str, Sequence[str], list[bytes]], JobExtractor]


def code_lines(source: str, function: str = "") -> int:
    """Lines that are not blank, comments, or docstrings; of one function when it is named."""
    tree = ast.parse(source)
    docstrings: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docstrings.update(range(first.lineno, first.end_lineno + 1))
    chosen = range(1, len(source.splitlines()) + 1)
    if function:
        # The first of that name: the use case comes before the classes that share the name.
        found = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == function
        ]
        if not found:
            raise EvalSetError(f"no function {function} to count")
        node = min(found, key=lambda item: item.lineno)
        chosen = range(node.lineno, node.end_lineno + 1)
    lines = source.splitlines()
    return sum(
        number not in docstrings
        and bool(lines[number - 1].strip())
        and not lines[number - 1].strip().startswith("#")
        for number in chosen
    )


class _Counted:
    """A chat model that counts what it was sent."""

    def __init__(self, model: Any, sent: list[int]):
        self._model = model
        self._sent = sent
        self.name = model.name

    def reply(self, messages: Any, tools: Any) -> Any:
        self._sent.append(
            sum(len(item.content) for item in messages)
            + sum(len(tool.description) + len(json.dumps(tool.input_schema)) for tool in tools)
        )
        return self._model.reply(messages, tools)


def _chat(set_dir: Path, tools: EvalTools, repeats: int) -> dict[str, Any]:
    sent: list[int] = []
    make_replay = tools.make_replay
    counted = replace(tools, make_replay=lambda steps: _Counted(make_replay(steps), sent))
    seconds: list[float] = []
    with tempfile.TemporaryDirectory() as folder:
        world = _build_world(set_dir, Path(folder), counted)
        for _ in range(repeats):
            sent.clear()
            started = time.perf_counter()
            results = _run_cases(set_dir, world, counted, None)
            seconds.append((time.perf_counter() - started) / len(results))
        metrics = _trajectory_metrics(world, results)
    attacks, _lines = injection_metrics(set_dir, tools.injection)
    return {
        # Compared one by one between the engines; ids and keys are random, so they are left out.
        "trajectories": [
            (
                item.case_id,
                [call.tool for call in item.run.calls],
                item.run.stopped_reason,
                item.score.tools_ok,
                item.score.filters_ok,
            )
            for item in results
        ],
        "metrics": {**metrics, **attacks},
        "model_calls": len(sent),
        "chars_sent": sum(sent),
        "ms_per_case": 1000 * statistics.median(seconds),
    }


def _extraction(set_dir: Path, tools: FrameworkTools, name: str, repeats: int) -> dict[str, Any]:
    cases = read_extraction_cases(set_dir)
    labels = read_gold_labels(set_dir.parent / "labels")
    with tempfile.TemporaryDirectory() as folder:
        world = _build_world(set_dir, Path(folder), tools.base)
    job = world.jobs["data-engineer-helsinki"]
    outcomes: dict[str, Extraction | None] = {}
    calls = 0
    chars = 0
    seconds: list[float] = []
    wrong: list[str] = []
    for case in cases:
        for _ in range(repeats):
            sent: list[bytes] = []
            extractor = tools.make_extractor(name, case.replies, sent)
            started = time.perf_counter()
            try:
                outcomes[case.id] = extractor.extract(job)
            except LlmError:
                outcomes[case.id] = None
            seconds.append(time.perf_counter() - started)
        calls += len(sent)
        chars += sum(len(body) for body in sent)
        if (outcomes[case.id] is not None) != case.accepted:
            wrong.append(case.id)
    # The gold labels of the example postings, each sent back as the model's reply.
    pairs = []
    for label in labels:
        reply = json.dumps(
            {
                "skills_required": list(label.skills_required),
                "skills_preferred": list(label.skills_preferred),
                "finnish": {"requirement": label.finnish.requirement, "level": label.finnish.level},
                "swedish": {"requirement": label.swedish.requirement, "level": label.swedish.level},
                "english": {"requirement": label.english.requirement, "level": label.english.level},
                "experience_years_min": label.experience_years_min,
                "city": label.city,
                "work_mode": label.work_mode,
                "deadline": None if label.deadline is None else label.deadline.isoformat(),
            }
        )
        found = tools.make_extractor(name, [reply], []).extract(job)
        pairs.append((label, replace(found, job_id=label.job_id)))
    scores = score_pairs(pairs)
    return {
        "outcomes": outcomes,
        "cases": len(cases),
        "as_labelled": len(cases) - len(wrong),
        "wrong": wrong,
        "field_scores": scores,
        "model_calls": calls,
        "chars_sent": chars,
        "ms_per_case": 1000 * statistics.median(seconds),
    }


def run_frameworks_eval(argv: list[str], *, tools: FrameworkTools) -> int:
    parser = argparse.ArgumentParser(
        prog="eval frameworks", description="The hand-written code against the framework ports."
    )
    parser.add_argument("--set", type=Path, default=DEFAULT_SET, help="eval set directory")
    parser.add_argument("--repeats", type=int, default=5, help="timed runs of each case")
    args = parser.parse_args(argv)
    if args.repeats < 1:
        parser.error("--repeats must be 1 or more")
    chats = {name: _chat(args.set, tools.with_engine(name), args.repeats) for name in ENGINES}
    reads = {name: _extraction(args.set, tools, name, args.repeats) for name in EXTRACTORS}
    differences: list[str] = []
    old, new = (chats[name] for name in ENGINES)
    if old["trajectories"] != new["trajectories"]:
        differences.append("chat trajectories")
    differences += [
        f"chat metric {key}" for key in old["metrics"] if old["metrics"][key] != new["metrics"][key]
    ]
    first, second = (reads[name] for name in EXTRACTORS)
    differences += [
        f"extraction case {case}"
        for case in first["outcomes"]
        if first["outcomes"][case] != second["outcomes"][case]
    ]
    if first["field_scores"] != second["field_scores"]:
        differences.append("extraction field scores")

    print("Recorded and hand-written replies only: no model was called. Model quality: not measured.")
    print("\nChat (labelled messages and injection attacks)")
    print("| Number | plain loop | LangGraph |")
    print("|---|---|---|")
    for key in old["metrics"]:
        print(f"| {key} | {_show(old['metrics'][key])} | {_show(new['metrics'][key])} |")
    for key in ("model_calls", "chars_sent", "ms_per_case"):
        print(f"| {key} | {_show(old[key])} | {_show(new[key])} |")
    print("\nExtraction (fake replies and gold labels)")
    print("| Number | hand-written | Pydantic AI |")
    print("|---|---|---|")
    for key in ("cases", "as_labelled", "model_calls", "chars_sent", "ms_per_case"):
        print(f"| {key} | {_show(first[key])} | {_show(second[key])} |")
    print("\nCode lines (no blank lines, comments, or docstrings)")
    print("| Side | Lines |")
    print("|---|---|")
    for side, parts in CODE.items():
        total = sum(
            code_lines((PACKAGE / path).read_text(encoding="utf-8"), function)
            for path, function in parts
        )
        print(f"| {side} | {total} |")
    wrong = [f"{name}: {case}" for name, read in reads.items() for case in read["wrong"]]
    for line in wrong:
        print(f"not as labelled: {line}")
    for line in differences:
        print(f"differs: {line}")
    print(f"differences: {len(differences)}")
    return 1 if differences or wrong else 0


def _show(value: Any) -> str:
    if value is None:
        return "n/a"
    return f"{value:.3f}" if isinstance(value, float) else str(value)
