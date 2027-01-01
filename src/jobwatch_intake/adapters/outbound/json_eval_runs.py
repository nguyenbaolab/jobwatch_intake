"""Layer: adapters.outbound.
Role: One directory per eval run, with report.json and predictions/; one file per matching run.
Depends on: the standard library, pydantic, application, and domain.

The predictions are written in the format `eval --predictions` reads, so a model run can be scored
or ranked again without calling the model.
"""

from __future__ import annotations

import re
from dataclasses import asdict
from pathlib import Path
from typing import Sequence

from pydantic import TypeAdapter, ValidationError

from jobwatch_intake.adapters.outbound.atomic_json import write_json
from jobwatch_intake.application.eval_runs import (
    RUN_FORMAT,
    EvalRun,
    MatchRun,
    RunMeta,
    UnreadableRun,
)
from jobwatch_intake.domain.scoring import Extraction

REPORT = "report.json"
MATCH_SUFFIX = ".match.json"


def _stem(meta: RunMeta) -> str:
    # 2027-01-01T12:00:00+00:00 becomes 20270101T120000.
    moment = re.sub(r"[-:]", "", meta.created_at)[:15]
    name = re.sub(r"[^A-Za-z0-9_-]+", "-", meta.name).strip("-")[:40]
    return f"{moment}-{name}" if name else moment


def _free(directory: Path, stem: str, suffix: str = "") -> Path:
    """A run never overwrites an earlier one."""
    target, number = directory / f"{stem}{suffix}", 1
    while target.exists():
        number += 1
        target = directory / f"{stem}-{number}{suffix}"
    return target


def _prediction(item: Extraction) -> dict:
    languages = {
        name: {
            "requirement": getattr(item, name).requirement.value,
            "level": getattr(item, name).level.value,
        }
        for name in ("finnish", "swedish", "english")
    }
    return {
        "job_id": item.job_id,
        "skills_required": list(item.skills_required),
        "skills_preferred": list(item.skills_preferred),
        **languages,
        "experience_years_min": item.experience_years_min,
        "city": item.city,
        "work_mode": item.work_mode.value,
        "deadline": None if item.deadline is None else item.deadline.isoformat(),
    }


def _load(kind: type, path: Path):
    try:
        run = TypeAdapter(kind).validate_json(path.read_bytes())
    except (OSError, ValidationError) as exc:
        raise UnreadableRun(f"not a readable run: {path}") from exc
    if run.format != RUN_FORMAT:
        raise UnreadableRun(f"{path} has format {run.format}; this version reads {RUN_FORMAT}")
    return run


class JsonRunStore:
    def __init__(self, directory: Path):
        self._directory = directory

    def save_eval(self, run: EvalRun, predictions: Sequence[Extraction]) -> str:
        folder = _free(self._directory, _stem(run.meta))
        for item in predictions:
            write_json(folder / "predictions" / f"{item.job_id}.json", _prediction(item))
        # Last, so a folder with a report is complete.
        write_json(folder / REPORT, asdict(run))
        return str(folder)

    def save_match(self, run: MatchRun) -> str:
        return write_json(_free(self._directory, _stem(run.meta), MATCH_SUFFIX), asdict(run))

    def load_eval(self, path: str) -> EvalRun:
        """path is the run directory or its report.json."""
        target = Path(path)
        return _load(EvalRun, target / REPORT if target.is_dir() else target)

    def load_match(self, path: str) -> MatchRun:
        return _load(MatchRun, Path(path))
