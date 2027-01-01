"""Layer: test.
Role: Preparing reviews from a Celery queue. The broker is in memory or a temporary folder, so no
broker service is used. Redis has not been tried.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from jobwatch_intake.__main__ import main
from jobwatch_intake.adapters.inbound.task_queue import PREPARE_TASK, make_celery_app
from jobwatch_intake.application.llm import LlmError, LlmUnavailable
from tests.review_setup import save_example_job

celery_testing = pytest.importorskip("celery.contrib.testing.worker")
ROOT = Path(__file__).resolve().parents[2]
JOB_ID = "job-0123456789ab"


class Packet:
    application_id = "app-0123456789ab"


class Prepare:
    """Fail in the scripted ways, then succeed."""

    def __init__(self, *errors: Exception):
        self.errors = list(errors)
        self.calls: list[bool] = []
        self.done = threading.Event()

    def execute(self, job_id: str, retry_summary: bool = False):
        self.calls.append(retry_summary)
        if self.errors:
            error = self.errors.pop(0)
            if not self.errors:
                threading.Timer(0.5, self.done.set).start()
            raise error
        self.done.set()
        return Packet()


def run_one(prepare: Prepare, delays=(0, 0)) -> None:
    app = make_celery_app("memory://", lambda: prepare, delays=delays)
    with celery_testing.start_worker(app, pool="solo", perform_ping_check=False, loglevel="error"):
        app.send_task(PREPARE_TASK, args=[JOB_ID])
        assert prepare.done.wait(30), prepare.calls
        # Time for a wrong extra try to show up.
        time.sleep(1.5)


def test_a_model_server_that_does_not_answer_is_tried_again():
    prepare = Prepare(LlmUnavailable("down"), LlmUnavailable("down"))
    run_one(prepare)
    # The last try no longer asks for the summary error: a review without a summary is kept.
    assert prepare.calls == [True, True, False]


def test_the_tries_are_limited():
    prepare = Prepare(*[LlmUnavailable("down")] * 2)
    run_one(prepare, delays=(0,))
    assert prepare.calls == [True, False]


def test_a_refusal_is_not_tried_again():
    prepare = Prepare(LlmError("bad reply"))
    run_one(prepare)
    assert prepare.calls == [True]


@pytest.mark.parametrize("command", [["enqueue", JOB_ID], ["worker"]])
def test_without_a_broker_setting_nothing_connects(monkeypatch, capsys, command):
    monkeypatch.delenv("JOBWATCH_CELERY_BROKER", raising=False)
    assert main(command) == 1
    assert "JOBWATCH_CELERY_BROKER" in capsys.readouterr().err


def test_a_filesystem_broker_needs_a_folder_and_a_job_id_is_checked(monkeypatch, capsys):
    monkeypatch.setenv("JOBWATCH_CELERY_BROKER", "filesystem://")
    monkeypatch.delenv("JOBWATCH_CELERY_FOLDER", raising=False)
    assert main(["enqueue", JOB_ID]) == 1
    assert main(["enqueue", "not a job"]) == 2
    assert "JOBWATCH_CELERY_FOLDER" in capsys.readouterr().err


class StubModel(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        name = "summary" if "You summarize" in body else "extraction"
        reply = (ROOT / f"examples/llm/{name}-junior-data-engineer.json").read_text("utf-8")
        data = json.dumps({"choices": [{"message": {"content": reply}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def test_enqueue_and_worker_as_two_processes(tmp_path: Path):
    data = tmp_path / "data"
    job_id = save_example_job(data)
    (data / "profile.json").write_bytes((ROOT / "examples/profile.json").read_bytes())
    model = ThreadingHTTPServer(("127.0.0.1", 0), StubModel)
    threading.Thread(target=model.serve_forever, daemon=True).start()
    env = {
        **os.environ,
        "JOBWATCH_CELERY_BROKER": "filesystem://",
        "JOBWATCH_CELERY_FOLDER": str(tmp_path / "queue"),
        "JOBWATCH_LLM_BASE_URL": f"http://127.0.0.1:{model.server_port}",
        "NO_PROXY": "127.0.0.1",
    }
    command = [sys.executable, "-m", "jobwatch_intake"]
    log = tmp_path / "worker.log"
    try:
        subprocess.run(
            command + ["enqueue", job_id, "--data", str(data)], env=env, check=True, timeout=60
        )
        # The queued message holds the posting id, not the posting or the profile.
        with log.open("wb") as output:
            worker = subprocess.Popen(
                command + ["worker", "--data", str(data)], env=env, stdout=output, stderr=output
            )
            try:
                deadline = time.monotonic() + 60
                while not list((data / "reviews").glob("*.json")):
                    assert worker.poll() is None, log.read_text(errors="replace")
                    assert time.monotonic() < deadline, log.read_text(errors="replace")
                    time.sleep(0.2)
            finally:
                worker.kill()
                worker.wait(timeout=30)
    finally:
        model.shutdown()
        model.server_close()
