"""Layer: application.
Role: Load the local profile through the profile port.
Depends on: domain and the ports.
"""

from __future__ import annotations

from jobwatch_intake.application.ports import ProfileRepository
from jobwatch_intake.domain.profile import Profile


class LoadProfile:
    def __init__(self, profiles: ProfileRepository):
        self._profiles = profiles

    def execute(self) -> Profile:
        return self._profiles.load()
