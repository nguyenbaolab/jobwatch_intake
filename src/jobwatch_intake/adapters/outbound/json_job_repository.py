"""Layer: adapters.outbound.
Role: Write each posting to one JSON file, atomically.
Depends on: the standard library, application, domain, and the stored-job DTO.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from jobwatch_intake.adapters.outbound.stored_job_dto import StoredJobDTO
from jobwatch_intake.application.ports import UnreadableJob
from jobwatch_intake.domain.job_posting import InvalidJobPosting, JobPosting

log = logging.getLogger("save_job")


class JsonJobRepository:
    def __init__(self, out_dir: Path):
        self._out_dir = out_dir

    def _target(self, job_id: str) -> Path:
        return self._out_dir / f"{job_id}.json"

    def exists(self, job_id: str) -> bool:
        return self._target(job_id).exists()

    def locate(self, job_id: str) -> str:
        return str(self._target(job_id))

    def get(self, job_id: str) -> JobPosting | None:
        target = self._target(job_id)
        if not target.exists():
            return None
        # ValueError covers bad UTF-8, bad JSON, and a wrong shape.
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            return StoredJobDTO.model_validate(data).to_job()
        except (OSError, ValueError, RecursionError, InvalidJobPosting) as exc:
            raise UnreadableJob(f"stored posting {target} cannot be read: {exc}") from exc

    def list_all(self) -> tuple[JobPosting, ...]:
        if not self._out_dir.exists():
            return ()
        found: list[JobPosting] = []
        for path in sorted(self._out_dir.glob("job-*.json")):
            try:
                job = self.get(path.stem)
            except UnreadableJob as exc:
                log.warning("skipped a damaged posting: %s", exc)
                continue
            if job is None:
                continue
            if job.id != path.stem:
                log.warning("skipped %s: the id inside does not match the file name", path)
                continue
            found.append(job)
        return tuple(found)

    def save(self, job: JobPosting) -> str:
        self._out_dir.mkdir(parents=True, exist_ok=True)
        target = self._target(job.id)
        dto = StoredJobDTO.from_job(job)
        # Left out when empty, so a full posting keeps the shape it had before summaries.
        empty = {name for name in ("summary_only", "salary", "skills") if not getattr(dto, name)}
        payload = (
            json.dumps(
                dto.model_dump(mode="json", exclude=empty),
                ensure_ascii=False,
                indent=2,
            )
            + "\n"
        )
        temporary = target.with_suffix(".json.tmp")
        temporary.write_text(payload, encoding="utf-8", newline="\n")
        os.replace(temporary, target)
        log.debug("wrote %s (%d bytes)", target, len(payload.encode("utf-8")))
        return str(target)
