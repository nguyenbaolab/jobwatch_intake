"""Layer: test.
Role: Export and deletion of the user's data, from the page and the commands. All data is made up.
"""

from __future__ import annotations

import io
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import jobwatch_intake.__main__ as entry
from jobwatch_intake.__main__ import main
from jobwatch_intake.adapters.outbound.json_usage_ledger import JsonUsageLedger
from jobwatch_intake.adapters.outbound.local_user_data import LocalFiles
from jobwatch_intake.application.user_data import DeleteUserData, NotConfirmed
from jobwatch_intake.domain.usage import UsageEntry
from tests.chat_setup import hidden
from tests.review_setup import prepared


def add_usage(directory: Path, user: str, model: str) -> None:
    JsonUsageLedger(directory / "usage.jsonl").append(
        UsageEntry(datetime.now(timezone.utc), user, "summary", model, 10, 5, 0.25)
    )


def seeded(data: Path) -> Path:
    """A prepared review, both users in the ledger, and files the app did not make."""
    prepared(data)
    add_usage(data, "user-local", "mine")
    add_usage(data, "user-other", "theirs")
    (data / "keep-me.docx").write_text("not ours to delete", encoding="utf-8")
    (data / "labels").mkdir(exist_ok=True)
    (data / "labels" / "job-000000000000.json").write_text("{}", encoding="utf-8")
    (data / "profile.json.tmp").write_text("half a CV", encoding="utf-8")
    return data


def names(content: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def web(monkeypatch, data: Path) -> TestClient:
    served = []
    monkeypatch.setattr(entry, "serve_local", lambda app, host, port: served.append(app))
    assert main(["review", "--data", str(data)]) == 0
    return TestClient(served[0], base_url="http://127.0.0.1")


def test_export_holds_my_files_and_only_my_ledger_lines(tmp_path: Path):
    data = seeded(tmp_path / "data")
    out = tmp_path / "mine.zip"
    assert main(["export-data", "--data", str(data), "--out", str(out)]) == 0
    files = names(out.read_bytes())
    assert "profile.json" in files and any(name.startswith("reviews/") for name in files)
    assert b"mine" in files["my-usage.jsonl"] and b"theirs" not in files["my-usage.jsonl"]
    assert "keep-me.docx" not in files and "usage.jsonl" not in files
    # An existing file is not overwritten.
    assert main(["export-data", "--data", str(data), "--out", str(out)]) == 1


def test_the_command_deletes_nothing_without_the_word(tmp_path: Path):
    data = seeded(tmp_path)
    before = sorted(path.name for path in data.rglob("*"))
    assert main(["delete-data", "--data", str(data)]) == 2
    assert main(["delete-data", "--data", str(data), "--confirm", "delete"]) == 2
    assert sorted(path.name for path in data.rglob("*")) == before


def test_delete_removes_my_data_and_leaves_the_rest(tmp_path: Path, capsys):
    data = seeded(tmp_path)
    assert main(["delete-data", "--data", str(data), "--confirm", "DELETE"]) == 0
    assert not (data / "profile.json").exists() and not (data / "profile.json.tmp").exists()
    assert not (data / "jobs").exists() and not (data / "reviews").exists()
    assert (data / "keep-me.docx").exists() and (data / "labels").is_dir()
    [left] = JsonUsageLedger(data / "usage.jsonl").entries()
    assert left.user_id == "user-other"
    assert "keep-me.docx" in capsys.readouterr().out


def test_a_shared_directory_keeps_the_others_and_the_cache(tmp_path: Path, monkeypatch):
    data, shared = tmp_path / "data", tmp_path / "shared"
    prepared(data)
    add_usage(shared, "user-local", "mine")
    add_usage(shared, "user-other", "theirs")
    cache = shared / "llm_cache"
    cache.mkdir()
    (cache / f"{'a' * 64}.json").write_text('{"reply": "x"}', encoding="utf-8")
    monkeypatch.setenv("JOBWATCH_SHARED_DIR", str(shared))
    assert main(["delete-data", "--data", str(data), "--confirm", "DELETE"]) == 0
    assert (cache / f"{'a' * 64}.json").exists()
    assert [item.user_id for item in JsonUsageLedger(shared / "usage.jsonl").entries()] == [
        "user-other"
    ]


def test_a_link_out_of_the_directory_is_not_followed(tmp_path: Path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "private.txt").write_text("another person's", encoding="utf-8")
    data = tmp_path / "data"
    data.mkdir()
    try:
        (data / "notes").symlink_to(outside, target_is_directory=True)
    except OSError:
        junction = pytest.importorskip("_winapi")
        junction.CreateJunction(str(outside), str(data / "notes"))
    source = LocalFiles(data, own_cache=True)
    assert source.export() == () and source.delete() == 0
    assert (outside / "private.txt").exists()


def test_the_use_case_itself_needs_the_word(tmp_path: Path):
    data = seeded(tmp_path)
    with pytest.raises(NotConfirmed):
        DeleteUserData([LocalFiles(data, own_cache=True)]).execute("")
    assert (data / "profile.json").exists()


def test_the_page_needs_the_token_and_the_word(tmp_path: Path, monkeypatch):
    data = seeded(tmp_path)
    with web(monkeypatch, data) as browser:
        page = browser.get("/data")
        assert page.status_code == 200 and "profile (your CV)" in page.text
        assert page.headers["cache-control"] == "no-store"
        token = hidden(page.text, "csrf_token")
        for path in ("/data/export", "/data/delete"):
            assert browser.post(path, data={"confirm": "DELETE"}).status_code == 403
            assert browser.get(path).status_code == 405
        exported = browser.post("/data/export", data={"csrf_token": token})
        assert "attachment" in exported.headers["content-disposition"]
        assert b"theirs" not in names(exported.content)["my-usage.jsonl"]
        refused = browser.post("/data/delete", data={"csrf_token": token, "confirm": "yes"})
        assert refused.status_code == 400 and (data / "profile.json").exists()
        done = browser.post("/data/delete", data={"csrf_token": token, "confirm": "DELETE"})
        assert done.status_code == 200 and "Your data was deleted" in done.text
        assert not (data / "profile.json").exists()
        assert "theirs" in (data / "usage.jsonl").read_text(encoding="utf-8")


def test_delete_forgets_the_chat_and_says_it_is_an_ai(tmp_path: Path, monkeypatch):
    data = seeded(tmp_path)
    with web(monkeypatch, data) as browser:
        page = browser.get("/chat")
        assert "not a person" in page.text
        token = hidden(page.text, "csrf_token")
        # The message is kept even though no MCP server answers inside the test client.
        browser.post("/chat", data={"csrf_token": token, "message": "remember this line"})
        assert "remember this line" in browser.get("/chat").text
        browser.post("/data/delete", data={"csrf_token": token, "confirm": "DELETE"})
        assert "remember this line" not in browser.get("/chat").text
