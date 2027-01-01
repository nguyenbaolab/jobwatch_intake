"""Layer: test.
Role: The cost page and command, and the metering of chat turns. Made-up data only.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from jobwatch_intake.__main__ import main
from jobwatch_intake.adapters.outbound.demo_chat_model import DemoChatModel
from jobwatch_intake.adapters.outbound.json_usage_ledger import JsonUsageLedger
from jobwatch_intake.adapters.outbound.metered_chat_model import MeteredChatModel
from jobwatch_intake.adapters.outbound.system_clock import SystemClock
from jobwatch_intake.application.usage import CostMeter
from jobwatch_intake.domain.usage import Prices, UsageEntry
from tests.chat_setup import chatting
from tests.review_setup import prepared


def add(data: Path, user: str, model: str) -> None:
    now = datetime.now(timezone.utc)
    JsonUsageLedger(data / "usage.jsonl").append(
        UsageEntry(now, user, "summary", model, 10, 5, 0.25)
    )


def test_a_chat_turn_is_metered_and_its_time_is_reported(tmp_path: Path, capsys, monkeypatch):
    prepared(tmp_path)
    meter = CostMeter(JsonUsageLedger(tmp_path / "usage.jsonl"), "user-local", SystemClock())
    model = MeteredChatModel(DemoChatModel(), meter, Prices(0, 0))
    with chatting(tmp_path, model) as browser:
        browser.send("search data")
    entries = JsonUsageLedger(tmp_path / "usage.jsonl").entries()
    assert {item.step for item in entries} == {"chat"} and all(item.estimated for item in entries)
    assert main(["usage", "--data", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "user-local" in out and "p95" in out and "over 1 turn(s)" in out


def test_over_budget_the_chat_model_is_not_called(tmp_path: Path):
    prepared(tmp_path)
    meter = CostMeter(JsonUsageLedger(tmp_path / "usage.jsonl"), "user-local", SystemClock(), 0.0)
    with chatting(tmp_path, MeteredChatModel(DemoChatModel(), meter, Prices(1, 1))) as browser:
        page = browser.send("search data")
    assert "monthly budget" in page and "No tool was called." in page


def test_the_page_shows_one_user_and_the_command_shows_all(tmp_path: Path, capsys):
    prepared(tmp_path)
    add(tmp_path, "user-local", "mine")
    add(tmp_path, "user-other", "theirs")
    with chatting(tmp_path) as browser:
        # The chat test app has no usage route; the composed app does, and is tested below.
        assert browser.http.get("/usage").status_code in (404, 405)
    assert main(["usage", "--data", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "user-local" in out and "user-other" in out and "no chat turn yet" in out


def test_the_usage_page_of_the_review_screen(tmp_path: Path, monkeypatch):
    from fastapi.testclient import TestClient

    import jobwatch_intake.__main__ as entry

    add(tmp_path, "user-local", "mine")
    add(tmp_path, "user-other", "theirs")
    monkeypatch.setenv("JOBWATCH_MONTHLY_BUDGET_USD", "2")
    served = []
    monkeypatch.setattr(entry, "serve_local", lambda app, host, port: served.append(app))
    assert main(["review", "--data", str(tmp_path)]) == 0
    response = TestClient(served[0], base_url="http://127.0.0.1").get("/usage")
    assert response.status_code == 200
    assert "mine" in response.text and "theirs" not in response.text
    assert "budget 2 USD, 1.7500 USD left" in response.text
    assert response.headers["cache-control"] == "no-store"
