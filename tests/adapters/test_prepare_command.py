"""Layer: test.
Role: The prepare command with a person's own CV, wired as in production, with a stubbed HTTP post.
Depends on: the standard library, the entry point, and adapters. No network is used.
"""

import json
from pathlib import Path

import pytest

from jobwatch_intake.__main__ import main
from jobwatch_intake.adapters.outbound import openai_llm
from jobwatch_intake.application.llm import LlmError
from tests.review_setup import EXAMPLES, save_example_job

OWN_SECTIONS = [
    ("cv-summary", "summary", "Summary", "Backend developer who moved into data work."),
    ("cv-work", "experience", "Own Works Oy", "Ran nightly SQL reports at Own Works Oy."),
]


def _own_profile(data_dir: Path) -> None:
    profile = {
        "id": "profile-own",
        "display_name": "Sam Sample",
        "skills": ["sql"],
        "languages": [{"name": "english", "level": "fluent"}],
        "years_experience": 4,
        "location": "Helsinki",
        "cv_text": "\n".join(text for *_rest, text in OWN_SECTIONS) + "\nReferences on request.",
        "sections": [
            {"id": section_id, "kind": kind, "title": title, "text": text}
            for section_id, kind, title, text in OWN_SECTIONS
        ],
    }
    (data_dir / "profile.json").write_text(json.dumps(profile), encoding="utf-8")


def _stub_model(monkeypatch, *, failing: str = "") -> list[str]:
    requests: list[str] = []

    def post(url, headers, body, timeout):
        sent = body.decode("utf-8")
        requests.append(sent)
        step = "summary" if "You summarize" in sent else "extraction"
        if step == failing:
            raise LlmError("LLM request failed: timed out")
        reply = (EXAMPLES / "llm" / f"{step}-junior-data-engineer.json").read_text(encoding="utf-8")
        return json.dumps({"choices": [{"message": {"content": reply}}]}).encode("utf-8")

    monkeypatch.setattr(openai_llm, "_urllib_post", post)
    return requests


def test_prepare_command_uses_own_profile(tmp_path: Path, monkeypatch, capsys):
    job_id = save_example_job(tmp_path)
    _own_profile(tmp_path)
    requests = _stub_model(monkeypatch)
    assert main(["prepare", job_id, "--data", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "Review ready for app-" in out
    assert "review --data" in out
    packet_file = next((tmp_path / "reviews").glob("app-*.json"))
    packet = json.loads(packet_file.read_text(encoding="utf-8"))
    body = packet["letter"]["body"]
    for *_rest, text in OWN_SECTIONS:
        assert f"- {text}" in body
    assert "Example Labs" not in body
    assert "Relevant skills from my CV: SQL." in body
    # The CV never goes to the model.
    assert len(requests) == 2
    assert not [sent for sent in requests if "Own Works" in sent or "Sam Sample" in sent]
    application = json.loads(next((tmp_path / "applications").glob("app-*.json")).read_text(encoding="utf-8"))
    assert application["status"] == "draft"


def test_prepare_command_reports_a_missing_summary(tmp_path: Path, monkeypatch, capsys):
    job_id = save_example_job(tmp_path)
    _stub_model(monkeypatch, failing="summary")
    assert main(["prepare", job_id, "--data", str(tmp_path)]) == 0
    assert "Missing summary: LLM request failed: timed out" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("profile", "message"),
    (
        (None, "does not exist"),
        ("{broken", "cannot be read"),
        ('{"id": "profile-own", "cv_text": "secret line"}', "wrong shape"),
    ),
)
def test_prepare_command_explains_a_bad_profile_without_calling_the_model(
    tmp_path: Path, monkeypatch, capsys, profile, message
):
    job_id = save_example_job(tmp_path)
    requests = _stub_model(monkeypatch)
    path = tmp_path / "profile.json"
    path.unlink()
    if profile is not None:
        path.write_text(profile, encoding="utf-8")
    assert main(["prepare", job_id, "--data", str(tmp_path)]) == 1
    errors = capsys.readouterr().err
    assert message in errors
    assert "secret line" not in errors
    assert requests == []


def test_prepare_command_fails_clearly(tmp_path: Path, monkeypatch, capsys):
    job_id = save_example_job(tmp_path)
    _stub_model(monkeypatch, failing="extraction")
    assert main(["prepare", job_id, "--data", str(tmp_path)]) == 1
    assert "no review was prepared" in capsys.readouterr().err
    assert main(["prepare", "job-000000000009", "--data", str(tmp_path)]) == 1
    assert "Save the posting there first" in capsys.readouterr().err
    assert main(["prepare", "../profile", "--data", str(tmp_path)]) == 2
