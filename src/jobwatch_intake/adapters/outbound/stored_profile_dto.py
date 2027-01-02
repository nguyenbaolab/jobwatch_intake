"""Layer: adapters.outbound.
Role: JSON shape of one stored profile.
Depends on: pydantic and domain.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from jobwatch_intake.domain.gold_label import Level
from jobwatch_intake.domain.profile import CvSection, Profile, SectionKind, SpokenLanguage


class SpokenLanguageDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    level: Literal["basic", "good", "fluent", "native"]


class CvSectionDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    kind: Literal["summary", "skill", "language", "experience", "project", "education"]
    title: str
    text: str
    added_by_user: bool = False


class StoredProfileDTO(BaseModel):
    model_config = ConfigDict(extra="forbid", title="Profile")

    id: str
    display_name: str
    skills: list[str]
    languages: list[SpokenLanguageDTO]
    years_experience: int = Field(ge=0, le=30)
    location: str
    sections: list[CvSectionDTO]
    cv_text: str

    @classmethod
    def from_profile(cls, profile: Profile) -> StoredProfileDTO:
        return cls(
            id=profile.id,
            display_name=profile.display_name,
            skills=list(profile.skills),
            languages=[
                SpokenLanguageDTO(name=item.name, level=item.level.value)
                for item in profile.languages
            ],
            years_experience=profile.years_experience,
            location=profile.location,
            sections=[
                CvSectionDTO(
                    id=item.id,
                    kind=item.kind.value,
                    title=item.title,
                    text=item.text,
                    added_by_user=item.added_by_user,
                )
                for item in profile.sections
            ],
            cv_text=profile.cv_text,
        )

    def to_profile(self) -> Profile:
        return Profile(
            id=self.id,
            display_name=self.display_name,
            skills=tuple(self.skills),
            languages=tuple(
                SpokenLanguage(name=item.name, level=Level(item.level))
                for item in self.languages
            ),
            years_experience=self.years_experience,
            location=self.location,
            sections=tuple(
                CvSection(
                    id=item.id,
                    kind=SectionKind(item.kind),
                    title=item.title,
                    text=item.text,
                    added_by_user=item.added_by_user,
                )
                for item in self.sections
            ),
            cv_text=self.cv_text,
        )
