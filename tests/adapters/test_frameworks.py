"""Layer: test.
Role: The framework ports agree with the hand-written code: the eval command, and what the
Pydantic AI extractor does with a server that fails.
Depends on: pytest, LangGraph, Pydantic AI, and adapters.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("langgraph")
pytest.importorskip("pydantic_ai")

import httpx2

from jobwatch_intake.adapters.outbound.json_job_repository import JsonJobRepository
from jobwatch_intake.adapters.outbound.pydantic_ai_extractor import PydanticAiExtractor
from jobwatch_intake.application.llm import LlmError
from tests.review_setup import ROOT, save_example_job


def test_eval_frameworks_finds_no_difference():
    done = subprocess.run(
        [sys.executable, "-m", "jobwatch_intake", "eval", "frameworks", "--repeats", "1"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        timeout=600,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "differences: 0" in done.stdout


def test_the_port_asks_for_no_version_check():
    assert "PYDANTIC_AI_NO_VERSION_CHECK" in os.environ


def test_a_failing_server_is_a_model_error_and_is_not_retried(tmp_path: Path):
    job = JsonJobRepository(tmp_path / "jobs").get(save_example_job(tmp_path))
    requests: list[httpx2.Request] = []

    def refuse(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(500, json={"error": "down"})

    extractor = PydanticAiExtractor(
        "http://127.0.0.1:1",
        "fake",
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(refuse)),
    )
    with pytest.raises(LlmError):
        extractor.extract(job)
    assert len(requests) == 1
