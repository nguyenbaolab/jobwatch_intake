"""Layer: test.
Role: Check the fake LLM and the OpenAI-style adapter without calling the network.
Depends on: the outbound adapters and application.
"""

import http.client
import json
import urllib.error
import urllib.request

import pytest

from jobwatch_intake.adapters.outbound.fake_llm import FakeLlm
from jobwatch_intake.adapters.outbound.openai_llm import (
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    OpenAiCompatibleLlm,
    completions_url,
    llm_settings_from_env,
)
from jobwatch_intake.application.llm import LlmError, LlmMessage


def test_fake_llm_records_the_call_and_returns_the_reply():
    llm = FakeLlm(reply="short summary")
    result = llm.complete((LlmMessage(role="user", content="Summarize this posting."),))
    assert result.text == "short summary"
    assert result.model == "fake"
    assert llm.calls[0][0].content == "Summarize this posting."


def test_default_llm_settings_point_at_the_local_server(monkeypatch):
    monkeypatch.delenv("JOBWATCH_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("JOBWATCH_LLM_MODEL", raising=False)
    monkeypatch.delenv("JOBWATCH_LLM_API_KEY", raising=False)
    base_url, model, api_key = llm_settings_from_env()
    assert base_url == DEFAULT_BASE_URL == "http://127.0.0.1:8000"
    assert model == DEFAULT_MODEL == "colibri/qwen4-35b-a3b-colibri"
    assert api_key is None


def test_env_overrides_llm_settings(monkeypatch):
    monkeypatch.setenv("JOBWATCH_LLM_BASE_URL", "http://127.0.0.1:9000")
    monkeypatch.setenv("JOBWATCH_LLM_MODEL", "other-model")
    monkeypatch.setenv("JOBWATCH_LLM_API_KEY", "local-key")
    base_url, model, api_key = llm_settings_from_env()
    assert (base_url, model, api_key) == ("http://127.0.0.1:9000", "other-model", "local-key")


def test_openai_adapter_posts_chat_completions_through_the_injected_transport():
    seen: dict[str, object] = {}

    def fake_post(url: str, headers: dict[str, str], body: bytes, timeout: float) -> bytes:
        seen["url"] = url
        seen["headers"] = headers
        seen["payload"] = json.loads(body.decode("utf-8"))
        seen["timeout"] = timeout
        return json.dumps(
            {
                "model": DEFAULT_MODEL,
                "choices": [{"message": {"content": "extracted skills"}}],
            }
        ).encode("utf-8")

    llm = OpenAiCompatibleLlm(post=fake_post)
    result = llm.complete((LlmMessage(role="user", content="Extract skills."),))
    assert result.text == "extracted skills"
    assert seen["url"] == "http://127.0.0.1:8000/v1/chat/completions"
    assert seen["payload"]["model"] == DEFAULT_MODEL
    assert seen["payload"]["messages"][0]["content"] == "Extract skills."
    assert "Authorization" not in seen["headers"]


def test_completions_url_accepts_a_base_that_already_ends_with_v1():
    assert completions_url("http://127.0.0.1:8000/v1") == "http://127.0.0.1:8000/v1/chat/completions"


@pytest.mark.parametrize(
    "failure",
    (
        TimeoutError("timed out"),
        urllib.error.URLError("refused"),
        ConnectionResetError("reset"),
        http.client.RemoteDisconnected("closed without a reply"),
        http.client.IncompleteRead(b""),
    ),
)
def test_timeout_raises_llm_error(monkeypatch, failure):
    """A server that stops answering is an LlmError, whichever way the socket reports it."""

    def fail(request, timeout):
        raise failure

    monkeypatch.setattr(urllib.request, "urlopen", fail)
    with pytest.raises(LlmError, match="request failed"):
        OpenAiCompatibleLlm().complete((LlmMessage(role="user", content="hello"),))


def test_a_base_url_that_is_not_a_url_raises_llm_error():
    with pytest.raises(LlmError, match="request failed"):
        OpenAiCompatibleLlm(base_url="not a url").complete((LlmMessage(role="user", content="hi"),))
