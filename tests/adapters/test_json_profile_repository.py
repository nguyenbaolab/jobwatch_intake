"""Layer: test.
Role: Check the profile JSON adapter and the fictional example CV.
Depends on: the outbound adapter and domain.
"""

from pathlib import Path

from jobwatch_intake.adapters.outbound.json_profile_repository import JsonProfileRepository

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples" / "profile.json"


def test_example_profile_loads_and_keeps_section_ids(tmp_path: Path):
    target = tmp_path / "profile.json"
    target.write_text(EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    profile = JsonProfileRepository(target).load()
    assert profile.id == "profile-fake-ada"
    assert profile.display_name == "Ada Example"
    assert "python" in profile.skills
    assert profile.section("cv-experience-1").id == "cv-experience-1"
    assert profile.contains_quote("Python, SQL and Airflow")


def test_save_round_trip_leaves_no_temp_file(tmp_path: Path):
    source = JsonProfileRepository(EXAMPLE).load()
    target = tmp_path / "profile.json"
    JsonProfileRepository(target).save(source)
    assert list(tmp_path.glob("*.tmp")) == []
    loaded = JsonProfileRepository(target).load()
    assert loaded.cv_text == source.cv_text
    assert loaded.years_experience == 2
