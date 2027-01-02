"""Layer: application.
Role: Save the changes a person makes to their own profile.
Depends on: domain and the ports.
"""

from __future__ import annotations

from dataclasses import replace

from jobwatch_intake.application.ports import ProfileRepository
from jobwatch_intake.domain.profile import Profile, SectionKind, SpokenLanguage
from jobwatch_intake.domain.profile_edit import put_section, remove_section


class EditProfile:
    """Each method raises UnreadableProfile or InvalidProfile, and then nothing is written."""

    def __init__(self, profiles: ProfileRepository):
        self._profiles = profiles

    def basics(
        self,
        skills: tuple[str, ...],
        languages: tuple[SpokenLanguage, ...],
        years_experience: int,
        location: str,
    ) -> Profile:
        return self._save(
            replace(
                self._profiles.load(),
                skills=skills,
                languages=languages,
                years_experience=years_experience,
                location=location,
            )
        )

    def section(self, section_id: str, kind: SectionKind, title: str, text: str) -> Profile:
        return self._save(put_section(self._profiles.load(), section_id, kind, title, text))

    def delete_section(self, section_id: str) -> Profile:
        return self._save(remove_section(self._profiles.load(), section_id))

    def _save(self, profile: Profile) -> Profile:
        self._profiles.save(profile)
        return profile
