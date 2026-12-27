"""Layer: test.
Role: The demo command prepares a review with the fake LLM and does not submit.
Depends on: the standard library.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _demo_env() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")
    env.pop("JOBWATCH_LLM", None)
    env["JOBWATCH_LLM_BASE_URL"] = "http://127.0.0.1:1"
    return env


def test_demo_prepare_only_reaches_a_draft_review(tmp_path: Path):
    env = _demo_env()
    env["JOBWATCH_LLM"] = "real"
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "jobwatch_intake",
            "demo",
            "--prepare-only",
            "--data",
            str(tmp_path / "demo"),
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert "Review ready" in completed.stdout
    reviews = list((tmp_path / "demo" / "reviews").glob("app-*.json"))
    applications = list((tmp_path / "demo" / "applications").glob("app-*.json"))
    assert len(reviews) == 1
    assert len(applications) == 1
    application = json.loads(applications[0].read_text(encoding="utf-8"))
    packet = json.loads(reviews[0].read_text(encoding="utf-8"))
    assert application["status"] == "draft"
    assert packet["letter"]["claims"]
    assert packet["shown_at"] is None


def test_demo_refuses_a_non_local_bind(tmp_path: Path):
    env = _demo_env()
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "jobwatch_intake",
            "demo",
            "--prepare-only",
            "--host",
            "0.0.0.0",
            "--data",
            str(tmp_path / "demo"),
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 2
    assert "127.0.0.1" in completed.stderr


def test_demo_does_not_overwrite_an_existing_profile(tmp_path: Path):
    data_dir = tmp_path / "demo"
    data_dir.mkdir()
    custom = data_dir / "profile.json"
    custom.write_text('{"id": "profile-keep-me"}\n', encoding="utf-8")
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "jobwatch_intake",
            "demo",
            "--prepare-only",
            "--data",
            str(data_dir),
        ],
        cwd=ROOT,
        env=_demo_env(),
        capture_output=True,
        text=True,
        check=False,
    )
    assert custom.read_text(encoding="utf-8") == '{"id": "profile-keep-me"}\n'
    assert completed.returncode != 0
