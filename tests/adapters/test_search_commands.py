"""Layer: test.
Role: find-jobs and eval search on fake postings, and eval gate failing when search drops.
Depends on: the command line.
"""

import json
import shutil
from pathlib import Path

from jobwatch_intake.__main__ import main

ROOT = Path(__file__).resolve().parents[2]
SET = ROOT / "examples" / "eval"


def _data(tmp_path: Path) -> Path:
    draft = ROOT / "examples" / "junior-data-engineer-helsinki.txt"
    assert main([str(draft), "--out", str(tmp_path / "jobs")]) == 0
    shutil.copy(ROOT / "examples" / "profile.json", tmp_path / "profile.json")
    return tmp_path


def test_find_jobs_ranks_saved_postings_by_every_method(tmp_path, capsys):
    data = _data(tmp_path)
    for method in ("fulltext", "vector", "rrf"):
        assert main(["find-jobs", "python", "--data", str(data), "--method", method]) == 0
        assert "job-a1abfcca01d0" in capsys.readouterr().out
    assert main(["find-jobs", "--data", str(data)]) == 0
    assert "job-a1abfcca01d0" in capsys.readouterr().out
    assert main(["find-jobs", "zzz", "--data", str(data), "--method", "fulltext"]) == 0
    assert "No saved posting matches." in capsys.readouterr().out


def test_eval_search_works_on_the_fake_set_and_on_your_labels(tmp_path, capsys):
    assert main(["eval", "search", "--set", str(SET)]) == 0
    assert "rrf" in capsys.readouterr().out
    data = _data(tmp_path)
    sheet = tmp_path / "fit.csv"
    sheet.write_text("job_id,fit\njob-a1abfcca01d0,yes\n", encoding="utf-8")
    assert main(["eval", "search", "--fit", str(sheet), "--data", str(data)]) == 0
    assert "1 labelled postings, 1 marked fit" in capsys.readouterr().out
    sheet.write_text("job_id,fit\njob-a1abfcca01d0,no\n", encoding="utf-8")
    assert main(["eval", "search", "--fit", str(sheet), "--data", str(data)]) == 2


def test_the_gate_fails_when_search_stops_finding_the_fitting_postings(
    tmp_path, capsys, monkeypatch
):
    folder = tmp_path / "eval"
    shutil.copytree(SET, folder)
    for name in ("profile.json", "junior-data-engineer-helsinki.txt", "ohjelmistokehittaja-tampere.txt"):
        shutil.copy(SET.parent / name, tmp_path / name)
    data = json.loads((folder / "search.json").read_text("utf-8"))
    for person in data["people"]:
        person["query"] = "nothing-matches"
    (folder / "search.json").write_text(json.dumps(data), "utf-8")
    assert main(["eval", "gate", "--set", str(folder)]) == 1
    assert "FAIL search_rrf_mrr" in capsys.readouterr().out
