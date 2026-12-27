"""Layer: adapters.outbound.
Role: Read and write one profile JSON file.
Depends on: the standard library, domain, and the stored-profile DTO.
"""

from __future__ import annotations

from pathlib import Path

from jobwatch_intake.adapters.outbound.atomic_json import read_json, write_json
from jobwatch_intake.adapters.outbound.stored_profile_dto import StoredProfileDTO
from jobwatch_intake.domain.profile import Profile


class ProfileNotFound(Exception):
    """The profile file is missing."""


class JsonProfileRepository:
    def __init__(self, path: Path):
        self._path = path

    def load(self) -> Profile:
        if not self._path.exists():
            raise ProfileNotFound(f"profile file {self._path} does not exist")
        data = read_json(self._path)
        return StoredProfileDTO.model_validate(data).to_profile()

    def save(self, profile: Profile) -> str:
        payload = StoredProfileDTO.from_profile(profile).model_dump(mode="json")
        return write_json(self._path, payload)
