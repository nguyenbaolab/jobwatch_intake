"""Layer: test.
Role: The demo command prepares a review with the fake LLM and does not submit.
Depends on: the standard library.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _demo_env() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")
    env.pop("JOBWATCH_LLM", None)
    env["JOBWATCH_LLM_BASE_URL"] = "http://127.0.0.1:1"
    return env


def test_demo_prepare_only_reaches_a_draft_review(tmp_path: Path):
    env = _demo_env()
    env["JOBWATCH_LLM"] = "real"
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "jobwatch_intake",
            "demo",
            "--prepare-only",
            "--data",
            str(tmp_path / "demo"),
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert "Review ready" in completed.stdout
    reviews = list((tmp_path / "demo" / "reviews").glob("app-*.json"))
    applications = list((tmp_path / "demo" / "applications").glob("app-*.json"))
    assert len(reviews) == 1
    assert len(applications) == 1
    application = json.loads(applications[0].read_text(encoding="utf-8"))
    packet = json.loads(reviews[0].read_text(encoding="utf-8"))
    assert application["status"] == "draft"
    assert packet["letter"]["section_ids"]
    assert packet["shown_at"] is None


def test_demo_refuses_a_non_local_bind(tmp_path: Path):
    env = _demo_env()
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "jobwatch_intake",
            "demo",
            "--prepare-only",
            "--host",
            "0.0.0.0",
            "--data",
            str(tmp_path / "demo"),
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 2
    assert "127.0.0.1" in completed.stderr


def test_demo_does_not_overwrite_an_existing_profile(tmp_path: Path):
    data_dir = tmp_path / "demo"
    data_dir.mkdir()
    custom = data_dir / "profile.json"
    custom.write_text('{"id": "profile-keep-me"}\n', encoding="utf-8")
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "jobwatch_intake",
            "demo",
            "--prepare-only",
            "--data",
            str(data_dir),
        ],
        cwd=ROOT,
        env=_demo_env(),
        capture_output=True,
        text=True,
        check=False,
    )
    assert custom.read_text(encoding="utf-8") == '{"id": "profile-keep-me"}\n'
    assert completed.returncode != 0


def test_demo_rerun_after_submit_keeps_the_submitted_application(tmp_path: Path):
    from fastapi.testclient import TestClient

    from jobwatch_intake.adapters.outbound.json_application_repository import (
        JsonApplicationRepository,
    )
    from jobwatch_intake.adapters.outbound.json_draft_repository import JsonDraftRepository
    from jobwatch_intake.adapters.outbound.json_review_repository import JsonReviewRepository
    from tests.review_setup import make_app

    data_dir = tmp_path / "demo"
    first = subprocess.run(
        [
            sys.executable,
            "-m",
            "jobwatch_intake",
            "demo",
            "--prepare-only",
            "--data",
            str(data_dir),
        ],
        cwd=ROOT,
        env=_demo_env(),
        capture_output=True,
        text=True,
        check=False,
    )
    assert first.returncode == 0, first.stderr
    applications = list((data_dir / "applications").glob("app-*.json"))
    application_id = applications[0].stem
    client = TestClient(make_app(data_dir), base_url="http://127.0.0.1")
    page = client.get(f"/applications/{application_id}")
    marker = "name='csrf_token' value='"
    start = page.text.index(marker) + len(marker)
    token = page.text[start : page.text.index("'", start)]
    submitted = client.post(
        f"/applications/{application_id}/submit",
        data={"csrf_token": token, "idempotency_key": f"submit-{application_id}"},
        follow_redirects=True,
    )
    assert submitted.status_code == 200
    draft_before = JsonDraftRepository(data_dir / "drafts").get("draft-" + application_id[4:])
    packet_before = JsonReviewRepository(data_dir / "reviews").get(application_id)
    assert draft_before is not None and packet_before is not None
    second = subprocess.run(
        [
            sys.executable,
            "-m",
            "jobwatch_intake",
            "demo",
            "--prepare-only",
            "--data",
            str(data_dir),
        ],
        cwd=ROOT,
        env=_demo_env(),
        capture_output=True,
        text=True,
        check=False,
    )
    assert second.returncode == 0, second.stderr
    assert application_id in second.stdout
    stored = JsonApplicationRepository(data_dir / "applications").get(application_id)
    draft_after = JsonDraftRepository(data_dir / "drafts").get(draft_before.id)
    packet_after = JsonReviewRepository(data_dir / "reviews").get(application_id)
    assert stored is not None
    assert stored.status.value == "submitted"
    assert draft_after is not None and packet_after is not None
    assert draft_after.saved_at == draft_before.saved_at
    assert packet_after.prepared_at == packet_before.prepared_at
    assert packet_after.letter.body == packet_before.letter.body


def test_demo_serves_review_and_mcp(tmp_path: Path):
    import socket
    import time

    import anyio
    import httpx2
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    log = tmp_path / "server.log"

    async def use_tools() -> list:
        async with httpx2.AsyncClient(trust_env=False, timeout=10) as http:
            transport = streamable_http_client(f"{base}/mcp", http_client=http)
            async with Client(transport, read_timeout_seconds=10) as client:
                listed = await client.list_tools()
                found = await client.call_tool("jobwatch_search_jobs", {"query": ""})
                job_id = found.structured_content["jobs"][0]["job_id"]
                saved = await client.call_tool(
                    "jobwatch_save_draft",
                    {"job_id": job_id, "draft_text": "Hi.", "idempotency_key": "demo"},
                )
                return [len(listed.tools), saved.structured_content["application_id"]]

    with log.open("w", encoding="utf-8") as output:
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "jobwatch_intake",
                "demo",
                "--port",
                str(port),
                "--data",
                str(tmp_path / "demo"),
            ],
            cwd=ROOT,
            env=_demo_env(),
            stdout=output,
            stderr=subprocess.STDOUT,
        )
        try:
            with httpx2.Client(base_url=base, trust_env=False, timeout=10) as http:
                deadline = time.monotonic() + 30
                while True:
                    assert process.poll() is None, log.read_text(encoding="utf-8")
                    try:
                        assert http.get("/").status_code == 200
                        break
                    except httpx2.TransportError:
                        assert time.monotonic() < deadline, "the demo did not start"
                        time.sleep(0.1)
                count, application_id = anyio.run(use_tools)
                assert count == 5
                page = http.get(f"/applications/{application_id}")
                marker = "name='csrf_token' value='"
                start = page.text.index(marker) + len(marker)
                token = page.text[start : page.text.index("'", start)]
                done = http.post(
                    f"/applications/{application_id}/submit",
                    data={"csrf_token": token},
                    follow_redirects=True,
                )
                assert "Status: submitted" in done.text
        finally:
            process.terminate()
            process.wait(timeout=10)


def test_demo_serves_review_chat_and_mcp(tmp_path: Path):
    import time

    import httpx2

    from tests.chat_setup import Browser, free_port

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    log = tmp_path / "server.log"
    data_dir = tmp_path / "demo"
    env = _demo_env()
    env["JOBWATCH_LLM"] = "real"
    with log.open("w", encoding="utf-8") as output:
        process = subprocess.Popen(
            [sys.executable, "-m", "jobwatch_intake", "demo"]
            + ["--port", str(port), "--data", str(data_dir)],
            cwd=ROOT,
            env=env,
            stdout=output,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 30
            while True:
                assert process.poll() is None, log.read_text(encoding="utf-8")
                try:
                    browser = Browser(base)
                    break
                except httpx2.TransportError:
                    assert time.monotonic() < deadline, "the demo did not start"
                    time.sleep(0.1)
            job_id = next((data_dir / "jobs").glob("job-*.json")).stem
            application_id = next((data_dir / "applications").glob("app-*.json")).stem

            # The README sequence: find, read, profile, save a draft, submit, then interview.
            assert job_id in browser.send("search data")
            assert "<strong>jobwatch_get_job</strong>: ok" in browser.send(f"show {job_id}")
            assert "<strong>jobwatch_get_profile</strong>: ok" in browser.send("profile")
            browser.send(f"save draft {job_id}: I would like to apply.")
            assert application_id in browser.confirm()

            review = browser.http.get(f"/applications/{application_id}")
            assert "I would like to apply." in review.text
            marker = "name='csrf_token' value='"
            start = review.text.index(marker) + len(marker)
            token = review.text[start : review.text.index("'", start)]
            done = browser.http.post(
                f"/applications/{application_id}/submit",
                data={"csrf_token": token},
                follow_redirects=True,
            )
            assert "Status: submitted" in done.text

            browser.open()
            browser.send(f"set {application_id} interview")
            assert "Done after your Confirm." in browser.confirm()
            assert browser.http.get("/mcp").status_code == 405
            browser.close()
        finally:
            process.terminate()
            process.wait(timeout=10)
    stored = json.loads(
        (data_dir / "applications" / f"{application_id}.json").read_text(encoding="utf-8")
    )
    assert stored["status"] == "interview"
    printed = log.read_text(encoding="utf-8")
    assert f"Chat: {base}/chat" in printed
    logged = (data_dir / "chat_log.jsonl").read_text(encoding="utf-8")
    assert '"event": "turn"' in logged and "I would like to apply." not in logged
