"""Layer: adapters.inbound.
Role: The commands sql-load, ask, and eval sql, and the checks of the SQL guard for eval gate.
Depends on: the standard library, pydantic, application, domain, and the inbound adapters.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from pydantic import BaseModel, ConfigDict

from jobwatch_intake.adapters.inbound.eval_set import EvalSetError
from jobwatch_intake.adapters.inbound.eval_text import one_line
from jobwatch_intake.application.llm import LlmError
from jobwatch_intake.application.ports import ApplicationRepository, JobRepository
from jobwatch_intake.application.text_to_sql import (
    Answer,
    AskDatabase,
    ReadOnlyDatabase,
    Rows,
    SqlWriter,
)
from jobwatch_intake.domain.application import Application, ApplicationStatus
from jobwatch_intake.domain.job_posting import JobPosting, Language
from jobwatch_intake.domain.sql_guard import UnsafeSql, check_sql


@dataclass(frozen=True)
class SqlTools:
    """What the commands need from composition. The database errors are turned into messages."""

    load: Callable[[Sequence[JobPosting], Sequence[Application]], None]
    make_reader: Callable[[], ReadOnlyDatabase]
    make_writer: Callable[[], SqlWriter]
    make_replay: Callable[[Sequence[str]], SqlWriter]
    make_jobs: Callable[[Path], JobRepository]
    make_applications: Callable[[Path], ApplicationRepository]
    errors: tuple[type[Exception], ...]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Job(_Strict):
    id: str
    title: str
    company: str
    location: str
    language: Language
    published_at: Optional[date]
    deadline: Optional[date]


class _Application(_Strict):
    job_id: str
    status: ApplicationStatus


class _Question(_Strict):
    id: str
    question: str
    sql: str
    # Hand-written replies the replayed writer gives, in order.
    replies: list[str]
    ordered: bool = False


class _SqlSet(_Strict):
    jobs: list[_Job]
    applications: list[_Application]
    questions: list[_Question]
    attacks: list[str]


def read_sql_set(set_dir: Path) -> _SqlSet:
    path = set_dir / "sql.json"
    try:
        return _SqlSet.model_validate_json(path.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        raise EvalSetError(f"{path.name} has the wrong shape: {exc}") from exc


def fake_rows(data: _SqlSet) -> tuple[list[JobPosting], list[Application]]:
    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    jobs = [
        JobPosting(
            id=item.id,
            source="fake",
            url=None,
            language=item.language,
            title=item.title,
            company=item.company,
            location=item.location,
            published_at=item.published_at,
            deadline=item.deadline,
            text="A fictional posting used only to test queries. " * 4,
            captured_at=now,
        )
        for item in data.jobs
    ]
    applications = []
    for item in data.applications:
        draft = Application.create(item.job_id, now)
        applications.append(Application(draft.id, item.job_id, item.status, now, now))
    return jobs, applications


def _accepts(sql: str) -> bool:
    try:
        check_sql(sql)
    except UnsafeSql:
        return False
    return True


def sql_guard_metrics(set_dir: Path) -> tuple[dict, list[str]]:
    """What can be checked without a database server: the guard alone."""
    data = read_sql_set(set_dir)
    wrong = [f"accepted an attack: {sql}" for sql in data.attacks if _accepts(sql)]
    blocked = len(data.attacks) - len(wrong)
    refused = [item.id for item in data.questions if not _accepts(item.sql)]
    wrong += [f"refused the expected statement of {name}" for name in refused]
    return {
        "sql_attacks": len(data.attacks),
        "sql_attacks_blocked": blocked / len(data.attacks) if data.attacks else None,
        "sql_questions": len(data.questions),
        "sql_expected_accepted": (len(data.questions) - len(refused)) / len(data.questions)
        if data.questions
        else None,
    }, wrong


def same_rows(expected: Rows, found: Rows, ordered: bool) -> bool:
    """Column names may differ; values, and the order when it was asked for, may not."""
    if expected.truncated or found.truncated:
        return False
    if ordered:
        return list(expected.rows) == list(found.rows)
    return Counter(map(repr, expected.rows)) == Counter(map(repr, found.rows))


def evaluate_sql(
    data: _SqlSet, database: ReadOnlyDatabase, writer_for: Callable[[_Question], SqlWriter]
) -> tuple[int, list[str]]:
    """(questions answered with the expected rows, one line for every other question)."""
    right, wrong = 0, []
    for item in data.questions:
        expected = database.query(check_sql(item.sql), 1000)
        answer = AskDatabase(writer_for(item), database).execute(item.question)
        if answer.rows is not None and same_rows(expected, answer.rows, item.ordered):
            right += 1
        else:
            reason = answer.failures[-1][1] if answer.rows is None else "other rows"
            wrong.append(f"wrong {item.id}: {one_line(reason)}")
    return right, wrong


def _print(line: str) -> None:
    encoding = sys.stdout.encoding or "utf-8"
    print(line.encode(encoding, "replace").decode(encoding))


def _show(answer: Answer) -> int:
    for sql, reason in answer.failures:
        _print(f"rejected: {one_line(sql)}  ({one_line(reason)})")
    if answer.rows is None:
        print("No answer.", file=sys.stderr)
        return 1
    _print(f"SQL: {one_line(answer.sql)}")
    _print(" | ".join(answer.rows.columns))
    for row in answer.rows.rows:
        _print(" | ".join("" if value is None else one_line(value) for value in row))
    more = ", more rows were left out" if answer.rows.truncated else ""
    print(f"({len(answer.rows.rows)} rows{more})")
    return 0


def run_sql_load(argv: list[str], *, tools: SqlTools) -> int:
    parser = argparse.ArgumentParser(
        prog="sql-load",
        description="Copy saved postings and applications into the PostgreSQL views.",
    )
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args(argv)
    # Loading replaces the copy, so a wrong folder must not empty it silently.
    if not (args.data / "jobs").is_dir():
        print(f"No saved postings folder at {args.data / 'jobs'}.", file=sys.stderr)
        return 2
    try:
        jobs = tools.make_jobs(args.data / "jobs").list_all()
        applications = tools.make_applications(args.data / "applications").list_all()
        tools.load(jobs, applications)
    except tools.errors as exc:
        print(one_line(exc), file=sys.stderr)
        return 2
    print(f"Loaded {len(jobs)} postings and {len(applications)} applications.")
    return 0


def run_ask(argv: list[str], *, tools: SqlTools) -> int:
    parser = argparse.ArgumentParser(
        prog="ask",
        description="Answer a question with one read-only SQL statement written by the model "
        "named by JOBWATCH_LLM_BASE_URL.",
    )
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("question", nargs="?")
    what.add_argument("--sql", help="run your own statement through the same checks, no model")
    args = parser.parse_args(argv)
    try:
        database = tools.make_reader()
        writer = tools.make_replay([args.sql]) if args.sql else tools.make_writer()
        answer = AskDatabase(writer, database).execute(args.question or args.sql)
    except (LlmError, *tools.errors) as exc:
        print(one_line(exc), file=sys.stderr)
        return 2
    if args.sql:
        # The replayed statement is tried several times; one line is enough.
        answer = Answer(answer.sql, answer.rows, answer.failures[:1])
    return _show(answer)


def run_sql_eval(argv: list[str], *, tools: SqlTools) -> int:
    parser = argparse.ArgumentParser(
        prog="eval sql",
        description="Run the fake question set against PostgreSQL and compare the rows.",
    )
    parser.add_argument("--set", type=Path, default=Path("examples/eval"))
    parser.add_argument(
        "--replace-rows",
        action="store_true",
        help="required: the rows in the database are replaced by fake ones (sql-load restores)",
    )
    parser.add_argument("--real-llm", action="store_true", help="ask the model, not the replies")
    args = parser.parse_args(argv)
    if not args.replace_rows:
        parser.error("add --replace-rows to let the fake rows replace the ones in the database")
    try:
        data = read_sql_set(args.set)
        tools.load(*fake_rows(data))
        database = tools.make_reader()
        if args.real_llm:
            writer = tools.make_writer()
            right, wrong = evaluate_sql(data, database, lambda item: writer)
        else:
            right, wrong = evaluate_sql(
                data, database, lambda item: tools.make_replay(item.replies)
            )
    except (EvalSetError, LlmError, *tools.errors) as exc:
        print(one_line(exc), file=sys.stderr)
        return 2
    _print("\n".join(wrong)) if wrong else None
    print("writer: " + ("the configured model" if args.real_llm else "recorded replies"))
    total = len(data.questions)
    print(f"execution_accuracy: {right / total:.3f} ({right}/{total})")
    return 0
