"""Layer: application.
Role: The record of one eval or matching run, and the port that keeps it.
Depends on: the standard library, domain, and application.

A run holds scores, wrong cells, and job ids. It holds no posting text and no CV text.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from enum import Enum
from typing import Protocol, Sequence

from jobwatch_intake.application.evaluate_extractor import Evaluation
from jobwatch_intake.domain.error_analysis import error_kind, most_common_errors
from jobwatch_intake.domain.gold_label import GoldLabel
from jobwatch_intake.domain.scoring import SCORED_FIELDS, Extraction

RUN_FORMAT = 1


class UnreadableRun(Exception):
    """A saved run cannot be read."""


@dataclass(frozen=True)
class RunMeta:
    created_at: str
    name: str
    # "llm", "predictions", "labels", or "fake:<kind>".
    source: str
    # Empty when no model was called.
    model: str = ""
    # "default" or "file:<hash>" of the extraction instructions; empty when no model was called.
    prompt: str = ""


@dataclass(frozen=True)
class FieldCount:
    field: str
    n: int
    correct: int
    n_nonempty: int
    correct_nonempty: int


@dataclass(frozen=True)
class SkillCount:
    field: str
    tp: int
    predicted: int
    gold: int


@dataclass(frozen=True)
class RunError:
    job_id: str
    field: str
    kind: str
    gold: str | int | list[str] | None
    prediction: str | int | list[str] | None


@dataclass(frozen=True)
class EvalRun:
    meta: RunMeta
    # job_id to a hash of the scored label values, to tell whether two runs used the same answers.
    labels: dict[str, str]
    fields: tuple[FieldCount, ...]
    skills: tuple[SkillCount, ...]
    errors: tuple[RunError, ...]
    failures: tuple[tuple[str, str], ...] = ()
    format: int = RUN_FORMAT

    def top_errors(self, limit: int = 3) -> tuple[tuple[str, str, int], ...]:
        return most_common_errors(
            [(error.job_id, error.field, error.kind) for error in self.errors], limit
        )


@dataclass(frozen=True)
class MatchRow:
    job_id: str
    score: int | None
    fits: bool


@dataclass(frozen=True)
class MatchRun:
    meta: RunMeta
    scoring_version: int
    k: int
    considered: int
    expected: float | None
    lowest: float | None
    highest: float | None
    # Best score first.
    rows: tuple[MatchRow, ...]
    failures: tuple[tuple[str, str], ...] = ()
    format: int = RUN_FORMAT


class RunStore(Protocol):
    def save_eval(self, run: EvalRun, predictions: Sequence[Extraction]) -> str:
        """Keep the run and what was predicted. Return where."""

    def save_match(self, run: MatchRun) -> str:
        """Keep one matching run. Return where."""

    def load_eval(self, path: str) -> EvalRun:
        """Raise UnreadableRun when it is missing or damaged."""

    def load_match(self, path: str) -> MatchRun:
        """Raise UnreadableRun when it is missing or damaged."""


def _plain(value: object) -> object:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (tuple, list)):
        return sorted(item.strip().lower() for item in value)
    return value


def _label_hash(label: GoldLabel) -> str:
    values = {}
    for name in SCORED_FIELDS:
        head, _, part = name.partition(".")
        value = getattr(label, head)
        values[name] = _plain(getattr(value, part) if part else value)
    text = json.dumps(values, sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(text.encode("ascii")).hexdigest()[:12]


def build_eval_run(meta: RunMeta, labels: Sequence[GoldLabel], result: Evaluation) -> EvalRun:
    gold = {label.job_id: label for label in labels}
    predicted = {item.job_id: item for item in result.predictions}
    errors = []
    for cell in result.scores.mismatches:
        expected, found = _plain(cell.gold), _plain(cell.prediction)
        kind = error_kind(
            cell.field, gold[cell.job_id], predicted.get(cell.job_id), expected, found
        )
        errors.append(RunError(cell.job_id, cell.field, kind, expected, found))
    return EvalRun(
        meta=meta,
        labels={label.job_id: _label_hash(label) for label in labels},
        fields=tuple(
            FieldCount(row.field, row.n, row.correct, row.n_nonempty, row.correct_nonempty)
            for row in result.scores.fields
        ),
        skills=tuple(
            SkillCount(row.field, row.tp, row.predicted, row.gold) for row in result.scores.skills
        ),
        errors=tuple(errors),
        failures=tuple((item.job_id, item.reason) for item in result.failures),
    )
