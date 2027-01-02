"""Layer: adapters.inbound.
Role: The job alert screen and the endpoints of the mail fetch: read the counters, run a fetch by
hand, and paste the description of a summary posting. The two writes need the session's CSRF token.
They answer with JSON, or lead back to the screen when its own forms sent them.
Depends on: the standard library, application, domain, FastAPI, and web_common.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from jobwatch_intake.adapters.inbound.web_common import (
    MAX_LONG_FORM_BYTES,
    Sessions,
    error_page,
    escape,
    page,
    read_form,
)
from jobwatch_intake.application.complete_job import CompleteJob
from jobwatch_intake.application.ingest_alerts import MailError
from jobwatch_intake.application.mail_fetch import MailBusy, MailCounts, MailReport, ReportMail
from jobwatch_intake.application.tracker import JobNotFound
from jobwatch_intake.domain.job_posting import (
    NOT_ENOUGH_FOR_DOCUMENTS,
    JOB_ID_PATTERN,
    InvalidJobPosting,
    JobPosting,
)


def _error(message: object, status: int) -> JSONResponse:
    return JSONResponse({"error": str(message)}, status_code=status)


_COUNTS = (
    ("mails_read", "Mails read"),
    ("saved", "Postings saved with a description"),
    ("summary", "Short listings, no description yet"),
    ("incomplete", "Incomplete, kept as drafts"),
    ("duplicates", "Duplicates"),
)


def _waiting(job: JobPosting, token: str) -> str:
    link = f"<p class='muted'>Link (never opened by this app): {escape(job.url)}</p>" if job.url else ""
    options = "".join(
        f"<option value='{code}'>{name}</option>"
        for code, name in (
            ("", "guess from the text"), ("en", "English"), ("fi", "Finnish"),
            ("sv", "Swedish"), ("vi", "Vietnamese"),
        )
    )
    return (
        f"<section id='{escape(job.id)}'><h3>{escape(job.title)}</h3>"
        f"<p>{escape(job.company)} · {escape(job.location or 'place not given')}</p>"
        f"<p>Salary: {escape(job.salary or 'not given')}<br>"
        f"Skills: {escape(', '.join(job.skills) or 'not given')}</p>{link}"
        f"<form class='primary' method='post' action='/jobs/{escape(job.id)}/description'>"
        f"<input type='hidden' name='csrf_token' value='{escape(token)}'>"
        "<input type='hidden' name='from_page' value='1'>"
        "<p><label>Job description (copy it from the posting yourself)<br>"
        "<textarea name='description' rows='6' maxlength='20000' required></textarea></label></p>"
        f"<p><label>Language <select name='language'>{options}</select></label></p>"
        "<button type='submit'>Save the description</button></form></section>"
    )


def render_mail(report: MailReport, token: str, done: str = "") -> str:
    last = report.last_run
    head = "<tr><th>Count</th><th>All runs</th><th>Last run, new only</th></tr>"
    rows = "".join(
        f"<tr><td>{label}</td><td>{getattr(report.totals, name)}</td>"
        f"<td>{'-' if last is None else getattr(last.counts, name)}</td></tr>"
        for name, label in _COUNTS
    )
    when = "<p class='muted'>No fetch has run yet.</p>"
    if last is not None:
        when = f"<p class='muted'>Last run: {escape(last.at.isoformat(timespec='seconds'))}</p>"
        if last.error:
            when += f"<p class='warn'>It failed: {escape(last.error)}</p>"
    saved = (
        f"<p class='warn' role='status'>Description saved. Now prepare its review: "
        f"<code>python -m jobwatch_intake prepare {escape(done)}</code></p>"
        if done
        else ""
    )
    waiting = "".join(_waiting(job, token) for job in report.waiting_description)
    return page(
        "Job alerts",
        "<h1>Job alerts by email</h1>"
        f"{saved}<table><thead>{head}</thead><tbody>{rows}</tbody></table>{when}"
        "<form class='primary' method='post' action='/mail/fetch'>"
        f"<input type='hidden' name='csrf_token' value='{escape(token)}'>"
        "<input type='hidden' name='from_page' value='1'>"
        "<button type='submit'>Fetch mail now</button></form>"
        "<p class='muted'>Reads one Gmail label, read-only. No link in a mail is opened.</p>"
        f"<h2>Short listings waiting for a description ({len(report.waiting_description)})</h2>"
        f"<p>{escape(NOT_ENOUGH_FOR_DOCUMENTS)} Skills can already be compared on your "
        "<a href='/profile'>profile page</a>.</p>"
        f"{waiting or '<p>None.</p>'}",
        current="/mail",
    )


def add_mail_routes(
    app: FastAPI,
    sessions: Sessions,
    *,
    fetch: Callable[[], MailCounts],
    report: ReportMail,
    complete: CompleteJob,
) -> None:
    @app.get("/mail", response_class=HTMLResponse)
    def screen(request: Request) -> Response:
        session = sessions.open(request)
        try:
            found = report.execute()
        except MailError as exc:
            return error_page(exc, 503)
        # Only the id of a stored posting is shown back, never other text from the address.
        done = request.query_params.get("done", "")
        done = done if JOB_ID_PATTERN.fullmatch(done) else ""
        return sessions.with_cookie(
            HTMLResponse(render_mail(found, session.csrf_token, done)), session
        )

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
    async def run_now(request: Request) -> Response:
        form = await read_form(request)
        if not sessions.csrf_ok(request, form):
            return _error("the request is not from this screen", 403)
        refuse = error_page if form.get("from_page") else _error
        try:
            counts = await run_in_threadpool(fetch)
        except MailBusy as exc:
            return refuse(exc, 409)
        except MailError as exc:
            return refuse(exc, 502)
        if form.get("from_page"):
            return RedirectResponse("/mail", status_code=303)
        return JSONResponse({"counts": asdict(counts)})

    @app.post("/jobs/{job_id}/description")
    async def add_description(job_id: str, request: Request) -> Response:
        form = await read_form(request, MAX_LONG_FORM_BYTES)
        if not sessions.csrf_ok(request, form):
            return _error("the request is not from this screen", 403)
        refuse = error_page if form.get("from_page") else _error
        try:
            job = await run_in_threadpool(
                complete.execute, job_id, form.get("description", ""), form.get("language", "")
            )
        except JobNotFound as exc:
            return refuse(exc, 404)
        except InvalidJobPosting as exc:
            return refuse(exc, 422)
        except OSError:
            return refuse("the posting could not be written", 503)
        if form.get("from_page"):
            return RedirectResponse(f"/mail?done={job.id}", status_code=303)
        return JSONResponse({"job_id": job.id, "summary_only": job.summary_only})
