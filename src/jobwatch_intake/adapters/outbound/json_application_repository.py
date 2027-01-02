"""Layer: adapters.outbound.
Role: Write each application to one JSON file.
Depends on: the standard library, domain, and the stored-application DTO.
"""

from __future__ import annotations

from pathlib import Path

from jobwatch_intake.adapters.outbound.atomic_json import read_json, write_json
from jobwatch_intake.adapters.outbound.stored_application_dto import StoredApplicationDTO
from jobwatch_intake.application.ports import UnreadableApplication
from jobwatch_intake.domain.application import Application


class JsonApplicationRepository:
    def __init__(self, directory: Path):
        self._directory = directory

    def _target(self, application_id: str) -> Path:
        return self._directory / f"{application_id}.json"

    def get(self, application_id: str) -> Application | None:
        target = self._target(application_id)
        if not target.exists():
            return None
        return self._read(target)

    def get_by_job(self, job_id: str) -> Application | None:
        for application in self.list_all():
            if application.job_id == job_id:
                return application
        return None

    def save(self, application: Application) -> str:
        payload = StoredApplicationDTO.from_application(application).model_dump(mode="json")
        return write_json(self._target(application.id), payload)

    def list_all(self) -> tuple[Application, ...]:
        if not self._directory.exists():
            return ()
        found: list[Application] = []
        for path in sorted(self._directory.glob("app-*.json")):
            found.append(self._read(path))
        return tuple(found)

    def _read(self, path: Path) -> Application:
        # ValueError covers bad UTF-8, bad JSON, and a wrong shape.
        try:
            return StoredApplicationDTO.model_validate(read_json(path)).to_application()
        except (OSError, ValueError, RecursionError) as exc:
            # The file name only: a message with the values would show them on a page.
            raise UnreadableApplication(f"stored application {path.name} cannot be read") from exc
