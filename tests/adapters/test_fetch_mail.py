"""Layer: test.
Role: The fetch-mail command from .eml files to saved postings and draft files.
Depends on: the command line and the files in examples/mail.
"""

import json
from pathlib import Path

from jobwatch_intake.__main__ import main

MAIL = Path(__file__).resolve().parents[2] / "examples" / "mail"


def fetch(data: Path, capsys, *more: str, eml: Path = MAIL) -> str:
    assert main(["fetch-mail", "--eml", str(eml), "--data", str(data), *more]) == 0
    return capsys.readouterr().out


def files(folder: Path) -> list[Path]:
    return sorted(folder.glob("*")) if folder.is_dir() else []


def test_complete_postings_are_saved_and_the_rest_wait_as_drafts(tmp_path: Path, capsys):
    out = fetch(tmp_path, capsys)
    saved = [json.loads(path.read_text(encoding="utf-8")) for path in files(tmp_path / "jobs")]
    assert sorted(job["company"] for job in saved) == [
        "Lumen Labs Oy",
        "Northwind Analytics Oy",
        "Polar Metrics Oy",
    ]
    assert {job["source"] for job in saved} == {"email"}
    assert all(job["published_at"] is None for job in saved)
    assert [job["company"] for job in saved if job.get("summary_only")] == ["Lumen Labs Oy"]
    assert len(files(tmp_path / "mail_incomplete")) == 1
    assert "1 saved as summary, no description" in out
    assert "1 NOT SAVED, missing content" in out
    assert "the email does not give: company" in out


def test_a_second_run_adds_nothing_and_keeps_an_edited_draft(tmp_path: Path, capsys):
    fetch(tmp_path, capsys)
    draft = files(tmp_path / "mail_incomplete")[0]
    draft.write_text("edited by hand", encoding="utf-8")
    out = fetch(tmp_path, capsys)
    assert "3 already saved, 1 NOT SAVED, draft already waiting" in out
    assert len(files(tmp_path / "jobs")) == 3
    assert draft.read_text(encoding="utf-8") == "edited by hand"


def test_a_finished_draft_goes_in_through_the_normal_command(tmp_path: Path, capsys):
    fetch(tmp_path, capsys)
    draft = next(
        path
        for path in files(tmp_path / "mail_incomplete")
        if "title: Backend Developer" in path.read_text(encoding="utf-8")
    )
    text = draft.read_text(encoding="utf-8").replace("company: \n", "company: Made Up Oy\n")
    draft.write_text(text, encoding="utf-8")
    assert main([str(draft), "--out", str(tmp_path / "jobs")]) == 0
    # The same link gives the same id, so the next run knows it.
    assert (tmp_path / "jobs" / f"{draft.stem}.json").is_file()
    assert "4 already saved" in fetch(tmp_path, capsys)


def test_a_dry_run_writes_nothing(tmp_path: Path, capsys):
    out = fetch(tmp_path, capsys, "--dry-run")
    assert "Dry run" in out and "would be saved" in out
    assert list(tmp_path.iterdir()) == []


def test_the_same_job_under_another_link_is_skipped_unless_asked(tmp_path: Path, capsys):
    fetch(tmp_path / "data", capsys)
    other = tmp_path / "other"
    other.mkdir()
    text = (MAIL / "alert-cards.eml").read_text(encoding="utf-8")
    (other / "again.eml").write_text(
        text.replace("jobs/2001", "click/999"), encoding="utf-8"
    )
    out = fetch(tmp_path / "data", capsys, eml=other)
    assert "looks like a saved posting, skipped" in out
    assert len(files(tmp_path / "data" / "jobs")) == 3
    fetch(tmp_path / "data", capsys, "--keep-look-alikes", eml=other)
    assert len(files(tmp_path / "data" / "jobs")) == 4


def test_missing_mail_settings_exit_1(tmp_path: Path, capsys, monkeypatch):
    for name in ("HOST", "USER", "PASSWORD"):
        monkeypatch.delenv(f"JOBWATCH_IMAP_{name}", raising=False)
    monkeypatch.chdir(tmp_path)
    assert main(["fetch-mail", "--data", str(tmp_path)]) == 1
    assert "JOBWATCH_IMAP_PASSWORD" in capsys.readouterr().err


def test_email_text_cannot_add_a_header_to_a_draft(tmp_path: Path, capsys):
    box = tmp_path / "box"
    box.mkdir()
    (box / "odd.eml").write_bytes(
        b"Subject: x\nContent-Type: text/plain\n\n"
        b"Title: Dev\r\x0bsource: evil\n"
    )
    fetch(tmp_path, capsys, eml=box)
    (draft,) = files(tmp_path / "mail_incomplete")
    header = draft.read_text(encoding="utf-8").split("\n---\n")[0].splitlines()
    assert [line for line in header if line.startswith("source:")] == ["source: email"]
