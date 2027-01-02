"""Layer: adapters.inbound.
Role: The JSON endpoints of the mail fetch: read the counters, run a fetch by hand, and paste the
description of a summary posting. The two writes need the session's CSRF token.
Depends on: the standard library, application, domain, FastAPI, and web_common.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from jobwatch_intake.adapters.inbound.web_common import Sessions, read_form
from jobwatch_intake.application.complete_job import CompleteJob
from jobwatch_intake.application.ingest_alerts import MailError
from jobwatch_intake.application.mail_fetch import MailBusy, MailCounts, ReportMail
from jobwatch_intake.application.tracker import JobNotFound
from jobwatch_intake.domain.job_posting import InvalidJobPosting


def _error(message: object, status: int) -> JSONResponse:
    return JSONResponse({"error": str(message)}, status_code=status)


def add_mail_routes(
    app: FastAPI,
    sessions: Sessions,
    *,
    fetch: Callable[[], MailCounts],
    report: ReportMail,
    complete: CompleteJob,
) -> None:
    @app.get("/mail/stats")
    def stats() -> JSONResponse:
        try:
            found = report.execute()
        except MailError as exc:
            return _error(exc, 503)
        last = found.last_run
        return JSONResponse(
            {
                "totals": asdict(found.totals),
                "last_run": None
                if last is None
                else {
                    "at": last.at.isoformat(),
                    "counts": asdict(last.counts),
                    "error": last.error,
                },
                "waiting_description": [
                    {
                        "job_id": job.id,
                        "title": job.title,
                        "company": job.company,
                        "location": job.location,
                        "salary": job.salary,
                        "skills": list(job.skills),
                        "url": job.url,
                    }
                    for job in found.waiting_description
                ],
            }
        )

    @app.post("/mail/fetch")
    async def run_now(request: Request) -> JSONResponse:
        if not sessions.csrf_ok(request, await read_form(request)):
            return _error("the request is not from this screen", 403)
        try:
            counts = await run_in_threadpool(fetch)
        except MailBusy as exc:
            return _error(exc, 409)
        except MailError as exc:
            return _error(exc, 502)
        return JSONResponse({"counts": asdict(counts)})

    @app.post("/jobs/{job_id}/description")
    async def add_description(job_id: str, request: Request) -> JSONResponse:
        form = await read_form(request)
        if not sessions.csrf_ok(request, form):
            return _error("the request is not from this screen", 403)
        try:
            job = await run_in_threadpool(
                complete.execute, job_id, form.get("description", ""), form.get("language", "")
            )
        except JobNotFound as exc:
            return _error(exc, 404)
        except InvalidJobPosting as exc:
            return _error(exc, 422)
        except OSError:
            return _error("the posting could not be written", 503)
        return JSONResponse({"job_id": job.id, "summary_only": job.summary_only})
