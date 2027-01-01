"""Layer: adapters.inbound.
Role: The person's fit / not fit answers: write the empty sheet and read the filled one.
Depends on: the standard library, application, and domain.
"""

from __future__ import annotations

import csv
import io
import random
from pathlib import Path
from typing import Sequence

from jobwatch_intake.domain.job_posting import JOB_ID_PATTERN, JobPosting

COLUMNS = ("job_id", "fit", "title", "company", "location")
_YES = {"yes", "y", "1"}
_NO = {"no", "n", "0"}


class FitLabelError(Exception):
    """The sheet cannot be used."""


def _cell(value: str) -> str:
    """Posting text in a spreadsheet: a leading = + - @ would be read as a formula."""
    value = " ".join(value.split())
    return f"'{value}" if value.startswith(("=", "+", "-", "@")) else value


def write_fit_template(
    path: Path, jobs: Sequence[JobPosting], count: int = 50, seed: int = 1
) -> int:
    """A random sample with an empty fit column, and no score, so the answer is not led by one."""
    if path.exists():
        raise FitLabelError(f"{path} already exists; it is not overwritten")
    chosen = sorted(jobs, key=lambda job: job.id)
    random.Random(seed).shuffle(chosen)
    chosen = chosen[:count]
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(COLUMNS)
    for job in chosen:
        writer.writerow(
            (job.id, "", _cell(job.title), _cell(job.company), _cell(job.location or ""))
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    # With a byte order mark, so Excel shows Finnish letters.
    path.write_text(buffer.getvalue(), encoding="utf-8-sig", newline="\n")
    return len(chosen)


def read_fit_labels(path: Path) -> tuple[dict[str, bool], int]:
    """({job_id: fits}, rows still empty). Excel may save with ';' between the cells."""
    try:
        # A sheet saved in another encoding still has readable ids and answers.
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as exc:
        raise FitLabelError(f"could not read {path}") from exc
    header = text.split("\n", 1)[0]
    delimiter = ";" if header.count(";") > header.count(",") else ","
    rows = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    if not {"job_id", "fit"} <= set(rows.fieldnames or ()):
        raise FitLabelError(f"{path} needs the columns job_id and fit")
    answers: dict[str, bool] = {}
    seen: set[str] = set()
    empty = 0
    for number, row in enumerate(rows, start=2):
        job_id = (row["job_id"] or "").strip()
        answer = (row["fit"] or "").strip().lower()
        if not job_id and not answer:
            continue
        if JOB_ID_PATTERN.fullmatch(job_id) is None:
            raise FitLabelError(f"{path.name} row {number}: '{job_id}' is not a job_id")
        if job_id in seen:
            raise FitLabelError(f"{path.name} row {number}: {job_id} appears twice")
        seen.add(job_id)
        if not answer:
            empty += 1
        elif answer in _YES or answer in _NO:
            answers[job_id] = answer in _YES
        else:
            raise FitLabelError(f"{path.name} row {number}: fit must be yes or no, not '{answer}'")
    return answers, empty
