"""Layer: test.
Role: Check LoadProfile with an in-memory store.
Depends on: application and domain.
"""

from jobwatch_intake.application.load_profile import LoadProfile
from jobwatch_intake.domain.gold_label import Level
from jobwatch_intake.domain.profile import CvSection, Profile, SectionKind, SpokenLanguage

CV = (
    "Ada Example, Helsinki.\n"
    "Junior data engineer with 2 years of project work.\n"
    "Skills: Python, SQL and Airflow."
)


class FakeProfileRepository:
    def __init__(self, profile: Profile) -> None:
        self._profile = profile

    def load(self) -> Profile:
        return self._profile

    def save(self, profile: Profile) -> str:
        self._profile = profile
        return "memory:profile"


def test_load_profile_returns_the_stored_profile():
    profile = Profile(
        id="profile-fake-ada",
        display_name="Ada Example",
        skills=("python", "sql"),
        languages=(SpokenLanguage(name="english", level=Level.good),),
        years_experience=2,
        location="Helsinki",
        sections=(
            CvSection(
                id="cv-skills",
                kind=SectionKind.skill,
                title="Skills",
                text="Skills: Python, SQL and Airflow.",
            ),
        ),
        cv_text=CV,
    )
    loaded = LoadProfile(FakeProfileRepository(profile)).execute()
    assert loaded.id == "profile-fake-ada"
    assert loaded.location == "Helsinki"
