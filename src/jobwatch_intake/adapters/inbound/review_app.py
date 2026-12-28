"""Layer: adapters.inbound.
Role: Local review screen. Bind is 127.0.0.1. Only POST with CSRF may mark submitted.
Depends on: the standard library, application, and FastAPI.
"""

from __future__ import annotations

import html
import secrets
from typing import Any, Callable
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response

from jobwatch_intake.application.idempotency import IdempotencyConflict, MissingIdempotencyKey
from jobwatch_intake.application.ports import UnreadableJob, UnreadableProfile
from jobwatch_intake.application.review import (
    ApproveFromReview,
    DisregardReview,
    LoadReview,
    MarkReviewShown,
    OutdatedReview,
    ReviewNotFound,
    ReviewNotShown,
    ReviewOutdated,
    ReviewRefused,
    ReviewView,
)
from jobwatch_intake.application.review_packet import ReviewPacket, UnreadableReview
from jobwatch_intake.application.tracker import ApplicationNotFound
from jobwatch_intake.domain.application import (
    APPLICATION_ID_PATTERN,
    IllegalTransition,
    SubmitRequiresUserApproval,
)
from jobwatch_intake.domain.cv_advice import SuggestionKind
from jobwatch_intake.domain.fit import FIT_THRESHOLD, FitAssessment
from jobwatch_intake.domain.letter import InvalidLetter
from jobwatch_intake.domain.profile import InvalidProfile

COOKIE_NAME = "jobwatch_review"
ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
SUGGESTION_LABELS = {
    SuggestionKind.move_up: "Move a section up",
    SuggestionKind.add_example: "Add an example, if true",
    SuggestionKind.missing_skill: "Skill not on your CV",
}


def hostname_of(host_header: str) -> str:
    host = host_header.strip().lower()
    if host.startswith("["):
        end = host.find("]")
        if end == -1:
            return host
        return host[1:end]
    if host.count(":") == 1:
        return host.split(":", 1)[0]
    return host


def escape(value: object) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _page(title: str, body: str) -> str:
    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        f"<title>{escape(title)}</title>"
        "<style>"
        "body{font-family:Georgia,serif;max-width:960px;margin:2rem auto;padding:0 1rem;line-height:1.45;}"
        "pre,blockquote{white-space:pre-wrap;background:#f6f4ef;padding:0.75rem;border:1px solid #ddd;}"
        "table{border-collapse:collapse;width:100%;margin:0.5rem 0 1.25rem;}"
        "th,td{border:1px solid #ccc;padding:0.4rem 0.5rem;vertical-align:top;text-align:left;}"
        ".warn{background:#fff4d6;border:1px solid #e0c36a;padding:0.75rem;}"
        ".muted{color:#444;}"
        "button{font-size:1rem;padding:0.4rem 0.8rem;margin-right:0.5rem;}"
        "</style></head><body>"
        f"{body}</body></html>"
    )


def _fit_cell(view: ReviewView) -> str:
    stale = " (out of date)" if view.changed else ""
    return f"{escape(view.packet.fit.score)}{stale}"


def render_index(views: tuple[ReviewView, ...], outdated: tuple[OutdatedReview, ...] = ()) -> str:
    rows = []
    for view in views:
        rows.append(
            "<tr>"
            f"<td><a href='/applications/{escape(view.application.id)}'>{escape(view.job.title)}</a></td>"
            f"<td>{escape(view.job.company)}</td>"
            f"<td>{escape(view.application.status.value)}</td>"
            f"<td>{_fit_cell(view)}</td>"
            "</tr>"
        )
    for review in outdated:
        rows.append(
            "<tr>"
            f"<td>{escape(review.application_id)}: stored review cannot be shown "
            "(older format or damaged). Prepare it again.</td>"
            "<td></td>"
            f"<td>{escape(review.status)}</td>"
            "<td></td>"
            "</tr>"
        )
    listing = (
        "<table><thead><tr><th>Posting</th><th>Company</th><th>Status</th><th>Fit</th></tr></thead>"
        f"<tbody>{''.join(rows) or '<tr><td colspan=4>No review packets yet.</td></tr>'}</tbody></table>"
    )
    body = (
        "<h1>Jobwatch review</h1>"
        "<p>This local screen is the only place a person can mark an application as submitted. "
        "The system never sends a letter and never opens an employer page.</p>"
        f"{listing}"
    )
    return _page("Jobwatch review", body)


def render_fit(fit: FitAssessment) -> str:
    """The score, the points of each part, what to check by hand, and the quoted reasons."""
    verdict = ""
    if fit.score is not None:
        side = "meets" if fit.score >= FIT_THRESHOLD else "is below"
        verdict = f" It {side} the threshold of {FIT_THRESHOLD}."
    parts = "".join(
        f"<tr><td>{escape(part.name)}</td><td>{escape(part.points)} / {escape(part.maximum)}</td></tr>"
        for part in fit.breakdown
    )
    total = sum(part.points for part in fit.breakdown)
    capped = ""
    if fit.score is not None and total > fit.score:
        capped = (
            f"<p>The parts add up to {escape(total)}. A missing required language "
            f"caps the score at {escape(fit.score)}.</p>"
        )
    warnings = ""
    if fit.warnings:
        items = "".join(f"<li>{escape(warning)}</li>" for warning in fit.warnings)
        warnings = f"<div class='warn'><h3>Warnings: check these yourself</h3><ul>{items}</ul></div>"
    reasons = "".join(
        "<tr>"
        f"<td>{escape(reason.statement)}</td>"
        f"<td><blockquote>{escape(reason.quote)}</blockquote></td>"
        "</tr>"
        for reason in fit.reasons
    ) or "<tr><td colspan=2>No reason could be quoted from the posting.</td></tr>"
    return (
        f"<p>Score: <strong>{escape(fit.score)}</strong> / 100.{verdict} "
        f"Scoring version {escape(fit.scoring_version)}.</p>"
        "<table><thead><tr><th>Part</th><th>Points</th></tr></thead>"
        f"<tbody>{parts}</tbody></table>"
        f"{capped}{warnings}"
        "<p>Code writes each reason. A skill or city name in quotation marks is what the model read "
        "from the posting.</p>"
        "<p>Each reason quotes the saved posting. A quote shows where the requirement was read, "
        "not that it was read correctly.</p>"
        "<table><thead><tr><th>Reason</th><th>Quote from the posting</th></tr></thead>"
        f"<tbody>{reasons}</tbody></table>"
    )


def _gaps(packet: ReviewPacket) -> str:
    """A box at the top naming what this review does not have."""
    missing = []
    if packet.summary is None:
        missing.append("the summary")
    if packet.suggestions_error:
        missing.append("the CV suggestions")
    if not missing:
        return ""
    return (
        "<section class='warn'><h2>This review is incomplete</h2>"
        f"<p>Missing: {escape(' and '.join(missing))}. Everything else was made as usual.</p></section>"
    )


def _summary(packet: ReviewPacket) -> str:
    if packet.summary is None:
        return (
            f"<p class='warn'>No summary was made: {escape(packet.summary_error)} "
            "Read the saved posting itself.</p>"
        )
    return f"<p>{escape(packet.summary.text)}</p>"


def _out_of_date(view: ReviewView) -> str:
    """The box at the top when the posting or the profile is not what was reviewed."""
    if not view.changed:
        return ""
    again = " Prepare the review again." if view.application.status.value == "draft" else ""
    return (
        "<section class='warn'><h2>This review is out of date</h2>"
        f"<p>Since it was prepared, {escape(' and '.join(view.changed))} changed. The results below "
        f"were made from the old version.{again}</p></section>"
    )


def _text_draft(view: ReviewView) -> str:
    """Text saved through MCP, apart from the letter and marked as not checked."""
    heading = "<h2>Draft text saved through MCP — not checked against your CV</h2>"
    if view.text_draft_unreadable:
        return (
            f"<section class='warn'>{heading}"
            "<p>Text was saved for this application, but it cannot be read.</p></section>"
        )
    if view.text_draft is None:
        return ""
    return (
        f"<section class='warn'>{heading}"
        "<p>Whoever called <code>jobwatch_save_draft</code> wrote this. It is not the letter above, "
        "and nothing here sends it.</p>"
        f"<p class='muted'>Saved {escape(view.text_draft.saved_at.isoformat())}</p>"
        f"<pre>{escape(view.text_draft.text)}</pre></section>"
    )


def render_review(view: ReviewView, csrf_token: str, idempotency_key: str) -> str:
    job = view.job
    packet = view.packet
    extraction = packet.extraction
    section_rows = []
    for section_id in packet.letter.section_ids:
        try:
            section = view.profile.section(section_id)
            title, kind = section.title, section.kind.value
        except InvalidProfile:
            title, kind = "(no longer in the CV)", ""
        section_rows.append(
            f"<tr><td>{escape(section_id)}</td><td>{escape(title)}</td><td>{escape(kind)}</td></tr>"
        )
    suggestions = "".join(
        "<tr>"
        f"<td>{escape(SUGGESTION_LABELS[suggestion.kind])}</td>"
        f"<td>{escape(suggestion.advice)}</td>"
        "</tr>"
        for suggestion in packet.cv_suggestions
    )
    if packet.suggestions_error:
        suggestions = (
            "<tr><td colspan=2 class='warn'>CV suggestions could not be made: "
            f"{escape(packet.suggestions_error)}</td></tr>"
        )
    elif not suggestions:
        suggestions = "<tr><td colspan=2>No suggestions for this posting.</td></tr>"
    skills_required = ", ".join(extraction.skills_required) or "(none)"
    skills_preferred = ", ".join(extraction.skills_preferred) or "(none)"
    status = view.application.status.value
    posting_changed = "the posting" in view.changed
    old_note = "<p class='warn'>Out of date: made before the change named at the top.</p>"
    # The summary and the requirements come from the posting alone; the rest also from the profile.
    from_posting = old_note if posting_changed else ""
    from_both = old_note if view.changed else ""
    posting_note = (
        "<p class='warn'>This is the posting as saved now, not the one that was scored.</p>"
        if posting_changed
        else ""
    )
    disregard_form = (
        "<form method='post' action='/applications/"
        f"{escape(view.application.id)}/disregard'>"
        f"<input type='hidden' name='csrf_token' value='{escape(csrf_token)}'>"
        "<button type='submit'>Stop: do not use this draft</button>"
        "</form>"
    )
    actions = ""
    if view.can_submit:
        actions = (
            "<form method='post' action='/applications/"
            f"{escape(view.application.id)}/submit'>"
            f"<input type='hidden' name='csrf_token' value='{escape(csrf_token)}'>"
            f"<input type='hidden' name='idempotency_key' value='{escape(idempotency_key)}'>"
            "<p>Apply yourself on the employer site first. This button only records that you marked "
            "the application as submitted. It does not send the letter.</p>"
            "<button type='submit'>Mark as submitted</button>"
            "</form>"
            f"{disregard_form}"
        )
    elif status == "submitted":
        actions = "<p><strong>Status: submitted.</strong> This record was set by the review button.</p>"
    elif packet.disregarded_at is not None:
        actions = (
            "<p><strong>Draft disregarded.</strong> Status stays draft. "
            "The system did not submit anything.</p>"
        )
    elif status == "draft" and view.changed:
        actions = (
            "<p class='warn'><strong>The submit button is hidden</strong> because this review is out "
            "of date. Prepare it again, then read the new one.</p>"
            f"{disregard_form if packet.shown else ''}"
        )
    else:
        actions = "<p>The submit button is available only after this review screen is shown.</p>"

    body = f"""
<h1>Review before any submit mark</h1>
<p class='muted'>Application {escape(view.application.id)} · status {escape(status)}</p>
{_out_of_date(view)}
<section>
<h2>What this system intends to do</h2>
<p>{escape(view.intended_action)}</p>
</section>
<section class='warn'>
<h2>Known limitation</h2>
<p>{escape(view.limitation)}</p>
<p>Read the posting, the CV, and the letter yourself. Do not rely on the score or the letter alone.</p>
</section>
{_gaps(packet)}
<section>
<h2>Saved posting</h2>
{posting_note}
<p><strong>{escape(job.title)}</strong> · {escape(job.company)} · {escape(job.location or '')}</p>
<p>Original link (shown only, never opened by this system): {escape(job.url or '(none)')}</p>
<pre>{escape(job.text)}</pre>
</section>
<section>
<h2>Summary</h2>
{from_posting}
{_summary(packet)}
</section>
<section>
<h2>Extracted requirements</h2>
{from_posting}
<table>
<tr><th>Required skills</th><td>{escape(skills_required)}</td></tr>
<tr><th>Preferred skills</th><td>{escape(skills_preferred)}</td></tr>
<tr><th>English</th><td>{escape(extraction.english.requirement.value)} / {escape(extraction.english.level.value)}</td></tr>
<tr><th>Finnish</th><td>{escape(extraction.finnish.requirement.value)} / {escape(extraction.finnish.level.value)}</td></tr>
<tr><th>Swedish</th><td>{escape(extraction.swedish.requirement.value)} / {escape(extraction.swedish.level.value)}</td></tr>
<tr><th>Minimum years</th><td>{escape(extraction.experience_years_min)}</td></tr>
<tr><th>City</th><td>{escape(extraction.city)}</td></tr>
<tr><th>Work mode</th><td>{escape(extraction.work_mode.value)}</td></tr>
<tr><th>Deadline</th><td>{escape(extraction.deadline)}</td></tr>
</table>
</section>
<section>
<h2>Fit score and reasons</h2>
{from_both}
{render_fit(packet.fit)}
</section>
<section>
<h2>Draft letter</h2>
{from_both}
<p>Assembled by code from the CV. No language model wrote any line of it.</p>
<pre>{escape(packet.letter.body)}</pre>
</section>
{_text_draft(view)}
<section>
<h2>CV sections copied into the letter</h2>
<table>
<thead><tr><th>CV section</th><th>Title</th><th>Kind</th></tr></thead>
<tbody>{''.join(section_rows)}</tbody>
</table>
</section>
<section>
<h2>CV suggestions</h2>
{from_both}
<p>Code writes these sentences. A skill name in quotation marks is what the model read from the posting, so check it. No CV text is written and the stored CV is not changed.</p>
<table>
<thead><tr><th>Type</th><th>Suggestion</th></tr></thead>
<tbody>{suggestions}</tbody>
</table>
</section>
<section>
<h2>Human decision</h2>
{actions}
</section>
<p><a href='/'>Back to the list</a></p>
"""
    return _page(f"Review {job.title}", body)


def create_review_app(
    load_review: LoadReview,
    mark_shown: MarkReviewShown,
    approve: ApproveFromReview,
    disregard: DisregardReview,
    csrf_tokens: dict[str, str] | None = None,
    lifespan: Callable[[Any], Any] | None = None,
) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    tokens = csrf_tokens if csrf_tokens is not None else {}

    @app.middleware("http")
    async def check_host(request: Request, call_next: Callable) -> Response:
        host = hostname_of(request.headers.get("host", ""))
        if host not in ALLOWED_HOSTS:
            response: Response = PlainTextResponse("Invalid Host header", status_code=400)
        else:
            response = await call_next(request)
        # No other page may put this screen in a frame and trick a click onto a button.
        response.headers["X-Frame-Options"] = "DENY"
        return response

    def _session(request: Request) -> tuple[str, str, bool]:
        session_id = request.cookies.get(COOKIE_NAME)
        created = False
        if not session_id or session_id not in tokens:
            session_id = secrets.token_urlsafe(24)
            tokens[session_id] = secrets.token_urlsafe(32)
            created = True
        return session_id, tokens[session_id], created

    def _with_cookie(response: Response, session_id: str, created: bool) -> Response:
        if created:
            response.set_cookie(
                COOKIE_NAME,
                session_id,
                httponly=True,
                samesite="strict",
                secure=False,
                path="/",
            )
        return response

    async def _form(request: Request) -> dict[str, str]:
        raw = (await request.body()).decode("utf-8")
        parsed = parse_qs(raw, keep_blank_values=True)
        return {key: values[0] if values else "" for key, values in parsed.items()}

    def _csrf_ok(request: Request, form: dict[str, str]) -> bool:
        session_id = request.cookies.get(COOKIE_NAME)
        expected = tokens.get(session_id or "")
        given = form.get("csrf_token", "")
        if not expected or not given:
            return False
        if not expected.isascii() or not given.isascii():
            return False
        try:
            return secrets.compare_digest(expected, given)
        except (TypeError, ValueError):
            return False

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request) -> Response:
        session_id, _token, created = _session(request)
        html_page = render_index(load_review.list_all(), load_review.list_outdated())
        return _with_cookie(HTMLResponse(html_page), session_id, created)

    @app.get("/applications/{application_id}", response_class=HTMLResponse)
    async def show(application_id: str, request: Request) -> Response:
        session_id, token, created = _session(request)
        if APPLICATION_ID_PATTERN.fullmatch(application_id) is None:
            return _with_cookie(
                HTMLResponse(_page("Not found", "<p>Review not found.</p>"), status_code=404),
                session_id,
                created,
            )
        try:
            mark_shown.execute(application_id)
            view = load_review.execute(application_id)
        except ReviewNotFound:
            return _with_cookie(
                HTMLResponse(_page("Not found", "<p>Review not found.</p>"), status_code=404),
                session_id,
                created,
            )
        except (UnreadableReview, UnreadableJob, UnreadableProfile, InvalidProfile) as exc:
            return _with_cookie(
                HTMLResponse(_page("Cannot show", f"<p>{escape(exc)}</p>"), status_code=409),
                session_id,
                created,
            )
        key = f"submit-{application_id}"
        html_page = render_review(view, token, key)
        return _with_cookie(HTMLResponse(html_page), session_id, created)

    @app.api_route("/applications/{application_id}/submit", methods=["GET", "PUT", "PATCH", "DELETE"])
    async def submit_not_post(application_id: str) -> Response:
        return PlainTextResponse("submitted can only be set by POST from the review form", status_code=405)

    @app.post("/applications/{application_id}/submit")
    async def submit(application_id: str, request: Request) -> Response:
        if APPLICATION_ID_PATTERN.fullmatch(application_id) is None:
            return PlainTextResponse("Review not found", status_code=404)
        form = await _form(request)
        if not _csrf_ok(request, form):
            return PlainTextResponse("CSRF token missing or invalid", status_code=403)
        key = form.get("idempotency_key") or f"submit-{application_id}"
        try:
            approve.execute(application_id, key)
        except ReviewNotFound:
            return PlainTextResponse("Review not found", status_code=404)
        except (ReviewNotShown, ReviewOutdated, UnreadableReview) as exc:
            return PlainTextResponse(str(exc), status_code=409)
        except (
            ApplicationNotFound,
            SubmitRequiresUserApproval,
            IllegalTransition,
            InvalidLetter,
            InvalidProfile,
            UnreadableJob,
            UnreadableProfile,
        ) as exc:
            return PlainTextResponse(str(exc), status_code=409)
        except (MissingIdempotencyKey, IdempotencyConflict) as exc:
            return PlainTextResponse(str(exc), status_code=409)
        return RedirectResponse(url=f"/applications/{application_id}", status_code=303)

    @app.post("/applications/{application_id}/disregard")
    async def disregard_draft(application_id: str, request: Request) -> Response:
        if APPLICATION_ID_PATTERN.fullmatch(application_id) is None:
            return PlainTextResponse("Review not found", status_code=404)
        form = await _form(request)
        if not _csrf_ok(request, form):
            return PlainTextResponse("CSRF token missing or invalid", status_code=403)
        try:
            disregard.execute(application_id)
        except ReviewNotFound:
            return PlainTextResponse("Review not found", status_code=404)
        except (ReviewNotShown, ReviewRefused, UnreadableReview) as exc:
            return PlainTextResponse(str(exc), status_code=409)
        return RedirectResponse(url=f"/applications/{application_id}", status_code=303)

    return app
