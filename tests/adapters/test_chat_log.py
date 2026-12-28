"""Layer: test.
Role: The chat log holds latency and counts, never what was said, and no guessed cost.
Depends on: adapters and application.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

from jobwatch_intake.adapters.outbound.json_chat_log import JsonChatLog
from jobwatch_intake.adapters.outbound.system_clock import SystemClock
from jobwatch_intake.application.chat import (
    CHAT_TOOLS,
    ChatReply,
    Conversation,
    ModelEvent,
    RunChatTurn,
    ToolOutcome,
    ToolSpec,
)
from tests.chat_setup import ScriptedChatModel, asks


class OneTool:
    def list_tools(self):
        return [ToolSpec("jobwatch_search_jobs", "", {"type": "object"}, True)]

    def call(self, name, arguments):
        return ToolOutcome(name, arguments, False, "SECRET-RESULT")


def rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_log_has_latency_and_no_message_text(tmp_path: Path):
    path = tmp_path / "chat_log.jsonl"
    model = ScriptedChatModel(
        asks(("jobwatch_search_jobs", {"query": "SECRET-ARGUMENT"})), ChatReply("SECRET-REPLY")
    )
    run = RunChatTurn(model, OneTool(), JsonChatLog(path), SystemClock(), CHAT_TOOLS)
    run.execute(Conversation(), "SECRET-MESSAGE")
    assert "SECRET" not in path.read_text(encoding="utf-8")
    logged = rows(path)
    assert [row["event"] for row in logged] == ["model", "tool", "model", "turn"]
    assert all(row["seconds"] >= 0 and row["at"] and row["turn_id"] for row in logged)
    assert len({row["turn_id"] for row in logged}) == 1
    tool = logged[1]
    assert (tool["tool"], tool["is_error"], tool["confirmed"], tool["result_chars"]) == (
        "jobwatch_search_jobs",
        False,
        False,
        len("SECRET-RESULT"),
    )
    turn = logged[-1]
    assert (turn["model_calls"], turn["tool_calls"], turn["stopped_reason"]) == (2, 1, "answered")


def model_event(prompt: int | None, completion: int | None) -> ModelEvent:
    return ModelEvent(
        datetime(2026, 1, 1, tzinfo=timezone.utc), "t", "m", 0.5, prompt, completion, True
    )


def test_cost_is_null_without_tokens_or_prices(tmp_path: Path, monkeypatch):
    path = tmp_path / "log.jsonl"
    JsonChatLog(path, 1.0, 2.0).record(model_event(None, None))
    JsonChatLog(path, 1.0, None).record(model_event(1000, 1000))
    JsonChatLog(path).record(model_event(1000, 1000))
    for name, value in (("IN", "not a number"), ("OUT", "2")):
        monkeypatch.setenv(f"JOBWATCH_LLM_PRICE_{name}_PER_MTOK", value)
    JsonChatLog.from_env(path).record(model_event(1000, 1000))
    assert [row["cost_usd"] for row in rows(path)] == [None] * 4
    monkeypatch.setenv("JOBWATCH_LLM_PRICE_IN_PER_MTOK", "3")
    monkeypatch.setenv("JOBWATCH_LLM_PRICE_OUT_PER_MTOK", "15")
    JsonChatLog.from_env(path).record(model_event(1_000_000, 100_000))
    assert rows(path)[-1]["cost_usd"] == 4.5
