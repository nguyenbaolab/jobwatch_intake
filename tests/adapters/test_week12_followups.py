"""Layer: test.
Role: The small findings of the week 1-2 review that were still open in week 12.
Depends on: pytest and the adapters under test.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from jobwatch_intake.adapters.outbound.json_predictions import JsonPredictionSource
from jobwatch_intake.adapters.outbound.openai_chat_model import OpenAiChatModel
from jobwatch_intake.adapters.outbound.openai_llm import OpenAiCompatibleLlm
from jobwatch_intake.application.chat import ChatMessage
from jobwatch_intake.application.llm import LlmError, LlmMessage
from tests.review_setup import make_app, prepared

DEEP = b"[" * 200_000


@pytest.mark.parametrize("folder", ("jobs", "applications", "profile"))
@pytest.mark.parametrize("damage", ("broken", "missing"))
def test_the_home_page_survives_a_damaged_or_missing_file(tmp_path: Path, folder, damage):
    application_id = prepared(tmp_path)
    if folder == "profile":
        target = tmp_path / "profile.json"
    else:
        target = next((tmp_path / folder).glob("*.json"))
    if damage == "broken":
        target.write_text("{broken", encoding="utf-8")
    else:
        target.unlink()
    with TestClient(make_app(tmp_path), base_url="http://127.0.0.1") as client:
        response = client.get("/")
        assert response.status_code == 200
        assert f"{application_id}: this review cannot be shown" in response.text
        assert client.get(f"/applications/{application_id}").status_code in (404, 409)


def test_a_deeply_nested_reply_is_a_model_error():
    llm = OpenAiCompatibleLlm(post=lambda *args: DEEP)
    with pytest.raises(LlmError):
        llm.complete([LlmMessage("user", "hello")])
    chat = OpenAiChatModel(post=lambda *args: DEEP)
    with pytest.raises(LlmError):
        chat.reply([ChatMessage("user", "hello")], [])


def test_a_number_written_as_text_is_a_failed_prediction(tmp_path: Path):
    (tmp_path / "job-0123456789ab.json").write_text(
        json.dumps({"experience_years_min": "3"}), encoding="utf-8"
    )
    predictions = JsonPredictionSource(tmp_path).predict([])
    assert predictions.items == ()
    assert "experience_years_min" in predictions.failures[0].reason


def test_a_submit_body_that_is_not_utf8_is_refused_not_a_crash(tmp_path: Path):
    application_id = prepared(tmp_path)
    with TestClient(make_app(tmp_path), base_url="http://127.0.0.1") as client:
        client.get(f"/applications/{application_id}")
        response = client.post(
            f"/applications/{application_id}/submit",
            content=b"csrf_token=\xff\xfe",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
    assert response.status_code == 403
