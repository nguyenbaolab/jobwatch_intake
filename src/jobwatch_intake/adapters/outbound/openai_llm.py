"""Layer: adapters.outbound.
Role: Call an OpenAI-style chat completions endpoint.
Depends on: the standard library and application.
"""

from __future__ import annotations

import http.client
import json
import os
import urllib.error
import urllib.request
from typing import Any, Callable, Sequence

from jobwatch_intake.application.llm import (
    LlmCompletion,
    LlmError,
    LlmMessage,
    LlmUnavailable,
)

DEFAULT_BASE_URL = "http://127.0.0.1:8000"
DEFAULT_MODEL = "colibri/qwen4-35b-a3b-colibri"
MAX_RESPONSE_BYTES = 10_000_000
ENV_BASE_URL = "JOBWATCH_LLM_BASE_URL"
ENV_MODEL = "JOBWATCH_LLM_MODEL"
ENV_API_KEY = "JOBWATCH_LLM_API_KEY"

Poster = Callable[[str, dict[str, str], bytes, float], bytes]


def well_formed(value: Any) -> Any:
    """Replace lone surrogates in model text, dict keys included.

    A JSON escape such as "\\ud800" parses into a character that cannot be encoded as UTF-8, so a
    page or a file holding it would fail every time it is written.
    """
    if isinstance(value, str):
        return value.encode("utf-8", "replace").decode("utf-8")
    if isinstance(value, list):
        return [well_formed(item) for item in value]
    if isinstance(value, dict):
        return {well_formed(key): well_formed(item) for key, item in value.items()}
    return value


def completions_url(base_url: str) -> str:
    trimmed = base_url.rstrip("/")
    if trimmed.endswith("/v1"):
        return trimmed + "/chat/completions"
    return trimmed + "/v1/chat/completions"


def llm_settings_from_env() -> tuple[str, str, str | None]:
    base_url = os.environ.get(ENV_BASE_URL, DEFAULT_BASE_URL).strip() or DEFAULT_BASE_URL
    model = os.environ.get(ENV_MODEL, DEFAULT_MODEL).strip() or DEFAULT_MODEL
    api_key = os.environ.get(ENV_API_KEY)
    if api_key is not None:
        api_key = api_key.strip() or None
    return base_url, model, api_key


def token_count(usage: Any, key: str) -> int | None:
    value = usage.get(key) if isinstance(usage, dict) else None
    return value if type(value) is int and value >= 0 else None


def _urllib_post(url: str, headers: dict[str, str], body: bytes, timeout: float) -> bytes:
    # urlopen also opens file: and ftp: addresses; a model server is neither.
    if not url.lower().startswith(("http://", "https://")):
        raise LlmError("LLM request failed: the base URL must start with http:// or https://")
    try:
        request = urllib.request.Request(url, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=timeout) as response:
            reply = response.read(MAX_RESPONSE_BYTES + 1)
        if len(reply) > MAX_RESPONSE_BYTES:
            raise LlmError("LLM request failed: the response is too large")
        return reply
    except urllib.error.HTTPError as exc:
        # A busy or broken server may answer later; any other refusal will be refused again.
        again = exc.code in (408, 429) or exc.code >= 500
        raise (LlmUnavailable if again else LlmError)(f"LLM request failed: {exc}") from exc
    # OSError covers URLError, a read timeout, and a dropped connection.
    except (OSError, http.client.HTTPException) as exc:
        raise LlmUnavailable(f"LLM request failed: {exc}") from exc
    # ValueError is a base URL that is not a URL.
    except ValueError as exc:
        raise LlmError(f"LLM request failed: {exc}") from exc


def default_poster() -> Poster:
    """The real HTTP call, shared with the chat model adapter."""
    return _urllib_post


class OpenAiCompatibleLlm:
    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        model: str = DEFAULT_MODEL,
        api_key: str | None = None,
        timeout: float = 30.0,
        post: Poster | None = None,
    ):
        self._base_url = base_url
        self._model = model
        self._api_key = api_key
        self._timeout = timeout
        self._post = post or _urllib_post

    @classmethod
    def from_env(cls, post: Poster | None = None) -> OpenAiCompatibleLlm:
        base_url, model, api_key = llm_settings_from_env()
        return cls(base_url=base_url, model=model, api_key=api_key, post=post)

    def complete(self, messages: Sequence[LlmMessage]) -> LlmCompletion:
        payload = {
            "model": self._model,
            "messages": [{"role": item.role, "content": item.content} for item in messages],
        }
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        raw = self._post(
            completions_url(self._base_url),
            headers,
            json.dumps(payload).encode("utf-8"),
            self._timeout,
        )
        try:
            data = json.loads(raw.decode("utf-8"))
            text = data["choices"][0]["message"]["content"]
        except (
            KeyError,
            IndexError,
            TypeError,
            json.JSONDecodeError,
            UnicodeDecodeError,
            RecursionError,
        ) as exc:
            raise LlmError("LLM response was not a chat completion") from exc
        if not isinstance(text, str):
            raise LlmError("LLM response content was not a string")
        model = data.get("model") if isinstance(data, dict) else None
        usage = data.get("usage")
        return LlmCompletion(
            text=well_formed(text),
            model=well_formed(model) if isinstance(model, str) else self._model,
            prompt_tokens=token_count(usage, "prompt_tokens"),
            completion_tokens=token_count(usage, "completion_tokens"),
        )
