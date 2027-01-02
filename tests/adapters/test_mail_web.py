"""Layer: test.
Role: The mail endpoints: counters, run now, and paste a description, with the CSRF check.
Depends on: adapters and FastAPI's test client.
"""

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from jobwatch_intake.__main__ import main
from jobwatch_intake.adapters.inbound.mail_web import add_mail_routes
from jobwatch_intake.adapters.inbound.web_common import Sessions
from jobwatch_intake.adapters.outbound.json_job_repository import JsonJobRepository
from jobwatch_intake.adapters.outbound.json_mail_stats import JsonMailStats
from jobwatch_intake.application.complete_job import CompleteJob
from jobwatch_intake.application.mail_fetch import MailBusy, MailCounts, ReportMail

MAIL = Path(__file__).resolve().parents[2] / "examples" / "mail-digest"


def test_counters_run_now_and_description(tmp_path: Path):
    assert main(["fetch-mail", "--eml", str(MAIL), "--data", str(tmp_path)]) == 0
    jobs = JsonJobRepository(tmp_path / "jobs")
    sessions = Sessions()
    app = FastAPI()
    runs: list[int] = []

    def run() -> MailCounts:
        runs.append(1)
        if len(runs) > 1:
            raise MailBusy("another mail fetch is running")
        return MailCounts(mails_read=2, summary=1)

    add_mail_routes(
        app,
        sessions,
        fetch=run,
        report=ReportMail(JsonMailStats(tmp_path), jobs),
        complete=CompleteJob(jobs),
    )
    tokens: list[str] = []

    @app.get("/token")
    def token(request: Request):
        session = sessions.open(request)
        tokens.append(session.csrf_token)
        from fastapi.responses import Response

        return sessions.with_cookie(Response(), session)

    client = TestClient(app)
    stats = client.get("/mail/stats").json()
    assert stats["totals"]["summary"] == 7 and len(stats["waiting_description"]) == 7
    job_id = stats["waiting_description"][0]["job_id"]

    assert client.post("/mail/fetch", data={}).status_code == 403
    assert client.post(f"/jobs/{job_id}/description", data={}).status_code == 403
    assert runs == []

    client.get("/token")
    form = {"csrf_token": tokens[0]}
    assert client.post("/mail/fetch", data=form).json()["counts"]["summary"] == 1
    assert client.post("/mail/fetch", data=form).status_code == 409

    url = f"/jobs/{job_id}/description"
    assert client.post(url, data={**form, "description": "short"}).status_code == 422
    text = "We are looking for a person to join our team and you will work with us. " * 4
    assert client.post(url, data={**form, "description": text}).json()["summary_only"] is False
    assert len(client.get("/mail/stats").json()["waiting_description"]) == 6
