"""Layer: test.
Role: Log records and the chat log hold no recognizable personal data. All values are made up.
Depends on: adapters and application.
"""

import io
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

import pytest

from jobwatch_intake.adapters.outbound.json_chat_log import JsonChatLog
from jobwatch_intake.adapters.outbound.redacted_logging import install_log_redaction
from jobwatch_intake.application.chat import ModelEvent

EMAIL = "anna.test@example.com"


@pytest.fixture
def output():
    original = logging.getLogRecordFactory()
    install_log_redaction()
    install_log_redaction()
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    log = logging.getLogger("test_redaction")
    log.addHandler(handler)
    try:
        yield log, stream
    finally:
        log.removeHandler(handler)
        logging.setLogRecordFactory(original)


def test_message_arguments_are_masked(output):
    log, stream = output
    log.warning("could not read %s of %s", "+358 40 123 4567", EMAIL)
    assert stream.getvalue() == "could not read [phone] of [email]\n"


def test_arguments_keep_their_shape_for_formatters_that_read_them(output):
    log, _stream = output
    seen: list = []
    handler = logging.Handler()
    handler.emit = seen.append
    log.addHandler(handler)
    try:
        log.warning("%s %s %d", "GET", "/mcp", 200)
        log.warning("%s %s %d", "GET", f"/x?mail={EMAIL}", 200)
    finally:
        log.removeHandler(handler)
    assert seen[0].args == ("GET", "/mcp", 200)
    assert seen[1].args == ("GET", "/x?mail=[email]", 200)


def test_a_traceback_is_masked(output):
    log, stream = output
    try:
        raise ValueError(f"bad input_value='{EMAIL}'")
    except ValueError:
        log.warning("failed", exc_info=True)
    text = stream.getvalue()
    assert "Traceback" in text and "[email]" in text
    assert EMAIL not in text


def test_a_broken_format_does_not_print_the_arguments(output):
    log, stream = output
    log.warning("%d items", EMAIL)
    assert EMAIL not in stream.getvalue()


def test_the_model_name_in_the_chat_log_is_masked(tmp_path: Path):
    path = tmp_path / "chat_log.jsonl"
    event = ModelEvent(
        at=datetime(2027, 1, 1, tzinfo=timezone.utc),
        turn_id="t",
        model=f"served-for-{EMAIL} " + "x" * 500,
        seconds=1.0,
        prompt_tokens=1,
        completion_tokens=1,
        ok=True,
    )
    JsonChatLog(path).record(event)
    row = json.loads(path.read_text(encoding="utf-8"))
    assert EMAIL not in row["model"] and len(row["model"]) == 200
    assert row["at"] == "2027-01-01T00:00:00+00:00"
