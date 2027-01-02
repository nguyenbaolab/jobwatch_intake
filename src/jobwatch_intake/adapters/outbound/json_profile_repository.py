"""Layer: adapters.outbound.
Role: Read and write one profile JSON file.
Depends on: the standard library, pydantic, application, domain, and the stored-profile DTO.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import ValidationError

from jobwatch_intake.adapters.outbound.atomic_json import read_json, write_json
from jobwatch_intake.adapters.outbound.stored_profile_dto import StoredProfileDTO
from jobwatch_intake.application.ports import UnreadableProfile
from jobwatch_intake.domain.profile import Profile


class ProfileNotFound(UnreadableProfile):
    """The profile file is missing."""


class JsonProfileRepository:
    def __init__(self, path: Path):
        self._path = path

    def load(self) -> Profile:
        if not self._path.exists():
            raise ProfileNotFound(f"profile file {self._path} does not exist")
        try:
            stored = StoredProfileDTO.model_validate(read_json(self._path))
        except ValidationError as exc:
            # Field names and messages only: the values are the person's CV.
            fields = "; ".join(
                f"{'.'.join(str(part) for part in err['loc']) or '(whole file)'}: {err['msg']}"
                for err in exc.errors()
            )
            raise UnreadableProfile(f"profile file {self._path} has the wrong shape: {fields}") from exc
        except (OSError, ValueError, RecursionError) as exc:
            raise UnreadableProfile(f"profile file {self._path} cannot be read: {exc}") from exc
        return stored.to_profile()

    def save(self, profile: Profile) -> str:
        payload = StoredProfileDTO.from_profile(profile).model_dump(mode="json")
        # Written only when true, so a profile nobody edited keeps its old shape.
        for section in payload["sections"]:
            if not section["added_by_user"]:
                del section["added_by_user"]
        return write_json(self._path, payload)
