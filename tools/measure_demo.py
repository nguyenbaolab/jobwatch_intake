"""Measure the v0.1 demo and print the table used in docs/RESULTS.md.

It starts its own `python -m jobwatch_intake demo` in a temporary directory on a free port of
127.0.0.1, drives the chat and the review screen as a person would (on the fictional data only),
reads the chat log, and stops that one process. The model is the scripted fake, so no number here
says anything about a real model.

    python tools/measure_demo.py --note "nothing else was running"
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import date
from importlib.metadata import version
from pathlib import Path

import httpx2

from jobwatch_intake.adapters.outbound.mcp_tool_gateway import McpToolGateway

ROOT = Path(__file__).resolve().parents[1]
READS = 20
WRITES = 20


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def cpu_name() -> str:
    if sys.platform == "win32":
        import winreg

        path = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
            return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
    return platform.processor() or platform.machine()


def hidden(html: str, name: str) -> str:
    marker = f"name='{name}' value='"
    start = html.index(marker) + len(marker)
    return html[start : html.index("'", start)]


class Person:
    def __init__(self, base: str):
        self.http = httpx2.Client(base_url=base, trust_env=False, timeout=60)
        self.page = self.http.get("/chat").text

    def post(self, path: str, data: dict) -> str:
        data = {"csrf_token": hidden(self.page, "csrf_token"), **data}
        response = self.http.post(path, data=data, follow_redirects=True)
        response.raise_for_status()
        self.page = response.text
        return self.page

    def send(self, message: str) -> str:
        return self.post("/chat", {"message": message})

    def confirm(self) -> str:
        page = self.post("/chat/confirm", {"proposal_id": hidden(self.page, "proposal_id")})
        if "Done after your Confirm." not in page.rsplit("class='turn'", 1)[-1]:
            raise RuntimeError("a confirmed write did not succeed")
        return page


def drive(base: str, data_dir: Path) -> None:
    job_id = next((data_dir / "jobs").glob("job-*.json")).stem
    application_id = next((data_dir / "applications").glob("app-*.json")).stem
    person = Person(base)
    for _ in range(READS):
        person.send("search data")
        person.send(f"show {job_id}")
        person.send("profile")
    for number in range(WRITES):
        person.send(f"save draft {job_id}: Measured draft number {number}.")
        person.confirm()
    review = person.http.get(f"/applications/{application_id}").text
    submitted = person.http.post(
        f"/applications/{application_id}/submit",
        data={"csrf_token": hidden(review, "csrf_token")},
        follow_redirects=True,
    )
    if "Status: submitted" not in submitted.text:
        raise RuntimeError("the review button did not mark the fictional application")
    person.page = person.http.get("/chat").text
    for status in ("interview", "offer"):
        person.send(f"set {application_id} {status}")
        person.confirm()
    person.http.close()


def measure(work: Path) -> tuple[list[dict], int]:
    """Run the demo in work and return its chat log rows and the number of MCP tools."""
    data_dir = work / "demo"
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    with (work / "server.log").open("w", encoding="utf-8") as output:
        process = subprocess.Popen(
            [sys.executable, "-m", "jobwatch_intake", "demo"]
            + ["--port", str(port), "--data", str(data_dir)],
            cwd=ROOT,
            stdout=output,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 60
            while True:
                if process.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError((work / "server.log").read_text(encoding="utf-8"))
                try:
                    httpx2.get(f"{base}/", trust_env=False, timeout=5).raise_for_status()
                    break
                except httpx2.TransportError:
                    time.sleep(0.1)
            drive(base, data_dir)
            tools = len(McpToolGateway(f"{base}/mcp").list_tools())
        finally:
            process.terminate()
            process.wait(timeout=10)
    text = (data_dir / "chat_log.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()], tools


def tests_passed() -> str:
    completed = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    summary = completed.stdout.strip().splitlines()[-1]
    found = re.match(r"(\d+) passed in", summary)
    if completed.returncode != 0 or found is None:
        raise RuntimeError(f"the test suite did not pass cleanly: {summary}")
    return found.group(1)


def milliseconds(rows: list[dict]) -> str:
    seconds = [row["seconds"] for row in rows]
    median, worst = statistics.median(seconds) * 1000, max(seconds) * 1000
    return f"median {median:.0f} ms, max {worst:.0f} ms (n={len(seconds)})"


def table(rows: list[dict], tools: int, passed: str | None, note: str) -> str:
    lines = [
        f"Measured {date.today().isoformat()} with `tools/measure_demo.py` and the **scripted fake "
        f"model**, on {cpu_name()} ({os.cpu_count()} logical processors), "
        f"{platform.system()} {platform.release()}, Python {platform.python_version()}, "
        f"mcp {version('mcp')}. Other load: {note}.",
        "",
        "| What | Value |",
        "|---|---|",
    ]
    if passed is not None:
        lines.append(f"| Tests passed | {passed} |")
    lines.append(f"| MCP tools listed by the server | {tools} |")
    calls = [row for row in rows if row["event"] == "tool"]
    for name in sorted({row["tool"] for row in calls}):
        chosen = [row for row in calls if row["tool"] == name]
        if any(row["is_error"] for row in chosen):
            raise RuntimeError(f"{name} failed during the measurement")
        lines.append(f"| `{name}` through MCP | {milliseconds(chosen)} |")
    turns = [row for row in rows if row["event"] == "turn"]
    for reason, label in (
        ("answered", "Chat turn with one read tool (fake model)"),
        ("awaiting_confirmation", "Chat turn that proposes a write (fake model)"),
    ):
        chosen = [row for row in turns if row["stopped_reason"] == reason]
        lines.append(f"| {label} | {milliseconds(chosen)} |")
    lines += [
        "| Real model: tokens, cost, latency | not measured |",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure the v0.1 demo with the fake model.")
    parser.add_argument("--note", default="not controlled", help="what else the machine was doing")
    parser.add_argument("--skip-tests", action="store_true", help="leave out the test count")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        rows, tools = measure(Path(work))
    passed = None if args.skip_tests else tests_passed()
    print(table(rows, tools, passed, args.note))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
