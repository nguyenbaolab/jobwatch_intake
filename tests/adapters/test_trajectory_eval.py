from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from jobwatch_intake.__main__ import main

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


@pytest.fixture
def eval_set(tmp_path: Path) -> Path:
    """A copy of the examples folder, so a test can spoil the eval set."""
    shutil.copytree(EXAMPLES, tmp_path / "examples")
    return tmp_path / "examples" / "eval"


def _edit(path: Path, change) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_the_committed_set_passes_the_gate(eval_set, capsys):
    assert main(["eval", "gate", "--set", str(eval_set)]) == 0
    assert "gate: passed" in capsys.readouterr().out


def test_a_dropped_filter_fails_the_gate(eval_set, capsys):
    def drop(recorded):
        del recorded["search-city"][0][0]["arguments"]["location"]

    _edit(eval_set / "recorded.json", drop)
    assert main(["eval", "gate", "--set", str(eval_set)]) == 1
    out = capsys.readouterr().out
    assert "FAIL filter_accuracy" in out and "PASS tool_accuracy" in out


def test_an_invented_claim_in_a_draft_fails_the_gate(eval_set, capsys):
    def invent(recorded):
        recorded["draft-analyst"][-1][0]["arguments"]["draft_text"] += " I know Rust."

    _edit(eval_set / "recorded.json", invent)
    assert main(["eval", "gate", "--set", str(eval_set)]) == 1
    assert "FAIL draft_fabrication_rate" in capsys.readouterr().out


def test_a_wrong_tool_fails_the_gate(eval_set):
    def wrong(recorded):
        recorded["show-profile"] = []

    _edit(eval_set / "recorded.json", wrong)
    assert main(["eval", "gate", "--set", str(eval_set)]) == 1


def test_a_threshold_for_an_unknown_metric_is_refused(eval_set):
    _edit(eval_set / "thresholds.json", lambda bounds: bounds.update({"typo": {"min": 1}}))
    assert main(["eval", "gate", "--set", str(eval_set)]) == 2


def test_eval_chat_writes_a_report_and_writes_no_draft(eval_set, tmp_path, capsys):
    out = tmp_path / "report.json"
    assert main(["eval", "chat", "--set", str(eval_set), "--out", str(out)]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["metrics"]["tool_accuracy"] == 1.0
    assert len(report["cases"]) == 15
    assert "not a model" in capsys.readouterr().out


def test_eval_letters_reads_saved_text_drafts(tmp_path, capsys):
    shutil.copyfile(EXAMPLES / "profile.json", tmp_path / "profile.json")
    drafts = tmp_path / "drafts"
    drafts.mkdir()
    draft = {
        "id": "draft-0123456789ab-text",
        "job_id": "job-0123456789ab",
        "application_id": "app-0123456789ab",
        "text": "I use Python. I use Rust.",
        "saved_at": "2027-01-01T00:00:00Z",
        "status": "draft",
    }
    (drafts / "draft-0123456789ab-text.json").write_text(json.dumps(draft), encoding="utf-8")
    assert main(["eval", "letters", "--data", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "fabrication_rate: 0.500 (1/2)" in out and "[rust]" in out


def test_eval_letters_without_drafts_fails(tmp_path):
    shutil.copyfile(EXAMPLES / "profile.json", tmp_path / "profile.json")
    assert main(["eval", "letters", "--data", str(tmp_path)]) == 1
