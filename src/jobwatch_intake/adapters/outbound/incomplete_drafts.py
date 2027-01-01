"""Layer: adapters.outbound.
Role: Write an alert that lacks something as a draft file in the format `jobwatch_intake` reads.
Depends on: the standard library and application.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Sequence

from jobwatch_intake.application.ingest_alerts import SOURCE, AlertPosting


class IncompleteDrafts:
    def __init__(self, directory: Path, jobs_dir: Path):
        self._directory = directory
        self._jobs_dir = jobs_dir

    def add(self, job_id: str, posting: AlertPosting, missing: Sequence[str]) -> tuple[str, bool]:
        target = self._directory / f"{job_id}.txt"
        if target.exists():
            return str(target), False
        header = {
            "source": SOURCE,
            "url": posting.url,
            "language": posting.language,
            "title": posting.title,
            "company": posting.company,
            "location": posting.location,
            "deadline": posting.deadline.isoformat() if posting.deadline else None,
        }
        lines = [
            "# Not saved yet: the job alert email did not hold everything a posting needs.",
            f"# missing: {'; '.join(missing)}",
            "# Open the link yourself, fill the empty lines, put the full posting text below",
            "# the --- line, then run:",
            f'#   python -m jobwatch_intake "{target}" --out "{self._jobs_dir}"',
        ]
        # One line per value, so email text cannot add a header line of its own.
        lines += [f"{key}: {' '.join((value or '').split())}" for key, value in header.items()]
        lines += ["---", posting.text]
        self._directory.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(".txt.tmp")
        temporary.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        os.replace(temporary, target)
        return str(target), True
