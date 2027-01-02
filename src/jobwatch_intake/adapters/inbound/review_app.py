"""Layer: adapters.inbound.
Role: Local review screen. Bind is 127.0.0.1. Only POST with CSRF may mark submitted.
Depends on: the standard library, application, FastAPI, and web_common.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Callable

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response

from jobwatch_intake.adapters.inbound.tailoring_panel import (
    Tailoring,
    render_cv_editor,
    render_editor,
    render_letter,
    render_panel,
)
from jobwatch_intake.adapters.inbound.web_common import (
    ALLOWED_HOSTS,
    CONTENT_SECURITY_POLICY,
    MAX_LONG_FORM_BYTES,
    Sessions,
    error_page,
    escape,
    hostname_of,
    page,
    read_form,
    visible,
)
from jobwatch_intake.application.export_letter import ExportRefused
from jobwatch_intake.application.idempotency import IdempotencyConflict, MissingIdempotencyKey
from jobwatch_intake.application.llm import LlmError
from jobwatch_intake.application.ports import (
    UnreadableApplication,
    UnreadableIdempotencyRecords,
    UnreadableJob,
    UnreadableProfile,
)
from jobwatch_intake.application.review import (
    ApproveFromReview,
    BrokenReview,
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
from jobwatch_intake.application.tailor import TailoringRefused
from jobwatch_intake.application.tracker import ApplicationNotFound
from jobwatch_intake.domain.application import (
    APPLICATION_ID_PATTERN,
    IllegalTransition,
    SubmitRequiresUserApproval,
)
from jobwatch_intake.domain.cv_advice import SuggestionKind
from jobwatch_intake.domain.fit import FIT_THRESHOLD, FitAssessment
from jobwatch_intake.domain.job_posting import NOT_ENOUGH_FOR_DOCUMENTS
from jobwatch_intake.domain.letter import InvalidLetter
from jobwatch_intake.domain.profile import InvalidProfile
from jobwatch_intake.domain.tailoring import InvalidPlan

SUGGESTION_LABELS = {
    SuggestionKind.move_up: "Move a section up",
    SuggestionKind.add_example: "Add an example, if true",
    SuggestionKind.missing_skill: "Skill not on your CV",
}


def _fit_cell(view: ReviewView) -> str:
    stale = " (out of date)" if view.changed else ""
    return f"{escape(view.packet.fit.score)}{stale}"


def _badge(status: str) -> str:
    return f"<span class='badge badge-{escape(status)}'>{escape(status)}</span>"


def render_index(
    views: tuple[ReviewView, ...],
    outdated: tuple[OutdatedReview, ...] = (),
    broken: tuple[BrokenReview, ...] = (),
) -> str:
    rows = []
    for view in views:
        rows.append(
            "<tr>"
            f"<td><a href='/applications/{escape(view.application.id)}'>{escape(view.job.title)}</a></td>"
            f"<td data-label='Company'>{escape(view.job.company)}</td>"
            f"<td data-label='Status'>{_badge(view.application.status.value)}</td>"
            f"<td data-label='Fit'>{_fit_cell(view)}</td>"
            "</tr>"
        )
    for review in outdated:
        rows.append(
            "<tr>"
            f"<td>{escape(review.application_id)}: stored review cannot be shown "
            "(older format or damaged). Prepare it again.</td>"
            "<td></td>"
            f"<td data-label='Status'>{_badge(review.status)}</td>"
            "<td></td>"
            "</tr>"
        )
    for item in broken:
        rows.append(
            f"<tr><td colspan=4>{escape(item.application_id)}: this review cannot be shown. "
            f"{escape(item.reason)}</td></tr>"
        )
    listing = (
        "<table class='stack'><thead><tr><th>Posting</th><th>Company</th><th>Status</th><th>Fit</th></tr></thead>"
        f"<tbody>{''.join(rows) or '<tr><td colspan=4>No review packets yet.</td></tr>'}</tbody></table>"
    )
    body = (
        "<h1>Jobwatch review</h1>"
        "<p>This local screen is the only place a person can mark an application as submitted. "
        "The system never sends a letter and never opens an employer page.</p>"
        f"{listing}"
        "<p><a href='/chat'>Chat over the Jobwatch tools</a> · "
        "<a href='/usage'>Model use and cost</a> · "
        "<a href='/data'>Your data: export or delete</a></p>"
    )
    return page("Jobwatch review", body, current="/")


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
        f"<p class='score'>Score: <strong>{escape(fit.score)}</strong> / 100.{verdict} "
        f"Scoring version {escape(fit.scoring_version)}.</p>"
        "<table><thead><tr><th>Part</th><th>Points</th></tr></thead>"
        f"<tbody>{parts}</tbody></table>"
        f"{capped}{warnings}"
        "<p>Code writes each reason. A skill or city name in quotation marks is what the model read "
        "from the posting.</p>"
        "<p>Each reason quotes the saved posting. A quote shows where the requirement was read, "
        "not that it was read correctly.</p>"
        "<table class='stack'><thead><tr><th>Reason</th><th>Quote from the posting</th></tr></thead>"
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
    return (
        "<p class='muted'>Written by an AI model from the posting. It can be wrong.</p>"
        f"<p>{escape(packet.summary.text)}</p>"
    )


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
    heading = (
        "<h2>Draft text saved through MCP — not checked against your CV</h2>"
        "<p class='muted'>Except for known skill names, which had to be on your profile.</p>"
    )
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
        f"<pre>{escape(visible(view.text_draft.text))}</pre></section>"
    )


def _stored_letter(packet: ReviewPacket) -> str:
    return (
        "<p>Assembled by code from the CV. No language model wrote any line of it.</p>"
        f"<pre>{escape(packet.letter.body)}</pre>"
    )


def render_review(
    view: ReviewView, csrf_token: str, api_panel: str = "", letter: str = ""
) -> str:
    """letter, when given, is the letter section with its editor; else the stored draft is shown."""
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
        "<form class='danger' method='post' action='/applications/"
        f"{escape(view.application.id)}/disregard'>"
        f"<input type='hidden' name='csrf_token' value='{escape(csrf_token)}'>"
        "<button type='submit'>Stop: do not use this draft</button>"
        "</form>"
    )
    actions = ""
    if view.can_submit:
        actions = (
            "<form class='primary' method='post' action='/applications/"
            f"{escape(view.application.id)}/submit'>"
            f"<input type='hidden' name='csrf_token' value='{escape(csrf_token)}'>"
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
<p><strong>{escape(job.title)}</strong> · {escape(job.company)} {_badge(status)}</p>
<p class='muted'>Application {escape(view.application.id)} · status {escape(status)}</p>
<nav class='jump' aria-label='On this page'><a href='#posting'>Posting</a><a href='#requirements'>Requirements</a><a href='#fit'>Fit</a><a href='#letter'>Letter</a><a href='#suggestions'>CV tips</a><a href='#decision'>Decision</a></nav>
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
<section id='posting' class='doc'>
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
<section id='requirements'>
<h2>Extracted requirements</h2>
{from_posting}
<table class='kv stack'>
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
<section id='fit'>
<h2>Fit score and reasons</h2>
{from_both}
{render_fit(packet.fit)}
</section>
<section id='letter' class='doc'>
<h2>Draft letter</h2>
{from_both}
{letter or _stored_letter(packet)}
</section>
{_text_draft(view)}
{api_panel}
<section>
<h2>CV sections copied into the letter</h2>
<table>
<thead><tr><th>CV section</th><th>Title</th><th>Kind</th></tr></thead>
<tbody>{''.join(section_rows)}</tbody>
</table>
</section>
<section id='suggestions'>
<h2>CV suggestions</h2>
{from_both}
<p>Code writes these sentences. A skill name in quotation marks is what the model read from the posting, so check it. No CV text is written and the stored CV is not changed.</p>
<table class='stack'>
<thead><tr><th>Type</th><th>Suggestion</th></tr></thead>
<tbody>{suggestions}</tbody>
</table>
</section>
<section id='decision'>
<h2>Human decision</h2>
{actions}
</section>
<p><a href='/'>Back to the list</a></p>
"""
    return page(f"Review {job.title}", body, current="/")


DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
# Why a document cannot be made, other than what was typed.
_CANNOT_EXPORT = (
    TailoringRefused,
    InvalidProfile,
    UnreadableProfile,
    UnreadableJob,
    UnreadableReview,
    UnreadableApplication,
    OSError,
)


def _download(document: bytes, media_type: str, name: str) -> Response:
    return Response(
        document,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


def create_review_app(
    load_review: LoadReview,
    mark_shown: MarkReviewShown,
    approve: ApproveFromReview,
    disregard: DisregardReview,
    sessions: Sessions | None = None,
    lifespan: Callable[[Any], Any] | None = None,
    tailoring: Tailoring | None = None,
) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    sessions = sessions or Sessions()

    @app.middleware("http")
    async def check_host(request: Request, call_next: Callable) -> Response:
        host = hostname_of(request.headers.get("host", ""))
        if host not in ALLOWED_HOSTS:
            response: Response = PlainTextResponse("Invalid Host header", status_code=400)
        else:
            response = await call_next(request)
        # No other page may put this screen in a frame and trick a click onto a button.
        response.headers["X-Frame-Options"] = "DENY"
        # The pages hold the profile, drafts, the conversation, and a CSRF token.
        response.headers["Cache-Control"] = "no-store"
        # A second barrier behind escaping, for every page that shows text written by others.
        response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
        return response

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request) -> Response:
        session = sessions.open(request)
        html_page = render_index(
            load_review.list_all(), load_review.list_outdated(), load_review.list_broken()
        )
        return sessions.with_cookie(HTMLResponse(html_page), session)

    @app.get("/applications/{application_id}", response_class=HTMLResponse)
    async def show(application_id: str, request: Request) -> Response:
        session = sessions.open(request)
        if APPLICATION_ID_PATTERN.fullmatch(application_id) is None:
            return sessions.with_cookie(
                HTMLResponse(page("Not found", "<h1>Not found</h1><p>Review not found.</p>"), status_code=404),
                session,
            )
        try:
            # Load first: a review that cannot be built must not count as seen.
            view = load_review.execute(application_id)
            view = replace(view, packet=mark_shown.execute(application_id))
        except ReviewNotFound:
            return sessions.with_cookie(
                HTMLResponse(page("Not found", "<h1>Not found</h1><p>Review not found.</p>"), status_code=404),
                session,
            )
        except (
            UnreadableReview,
            UnreadableApplication,
            UnreadableJob,
            UnreadableProfile,
            InvalidProfile,
        ) as exc:
            return sessions.with_cookie(
                HTMLResponse(page("Cannot show", f"<h1>Cannot show</h1><p class='warn'>{escape(exc)}</p>"), status_code=409),
                session,
            )
        panel = letter = ""
        if tailoring is not None:
            try:
                tailored = tailoring.load(application_id)
                panel = render_panel(
                    tailoring,
                    tailored,
                    session.csrf_token,
                    can_run=view.application.status.value == "draft" and not view.changed,
                )
                # An out-of-date letter is shown as stored, with no way to export it.
                if tailoring.export is not None and not tailored.outdated:
                    letter = render_letter(tailoring, tailored, session.csrf_token)
                if tailoring.cv is not None and not tailored.outdated:
                    letter += (
                        f"<p><a href='/applications/{escape(application_id)}/cv'>"
                        "Arrange your CV for this posting and download it</a></p>"
                    )
            except (TailoringRefused, InvalidProfile, UnreadableProfile, OSError) as exc:
                panel = f"<section class='warn'><p>API mode: {escape(exc)}</p></section>"
        if view.job.summary_only:
            panel, letter = "", f"<p class='warn'>{escape(NOT_ENOUGH_FOR_DOCUMENTS)}</p>"
        html_page = render_review(view, session.csrf_token, panel, letter)
        return sessions.with_cookie(HTMLResponse(html_page), session)

    @app.post("/applications/{application_id}/tailor")
    async def tailor(application_id: str, request: Request) -> Response:
        if APPLICATION_ID_PATTERN.fullmatch(application_id) is None:
            return error_page("Review not found", 404)
        form = await read_form(request)
        if not sessions.csrf_ok(request, form):
            return error_page("CSRF token missing or invalid", 403)
        if tailoring is None or tailoring.run is None:
            return error_page("API mode is off; nothing was sent", 409)
        try:
            await run_in_threadpool(tailoring.run, application_id)
        except (
            TailoringRefused,
            LlmError,
            InvalidPlan,
            InvalidProfile,
            UnreadableProfile,
            UnreadableJob,
            UnreadableReview,
            UnreadableApplication,
            OSError,
        ) as exc:
            return error_page(str(exc), 409)
        return RedirectResponse(f"/applications/{application_id}#letter", status_code=303)

    async def letter_file(
        application_id: str,
        request: Request,
        kind: str,
        media_type: str,
        make: Callable[[str, str, str], bytes] | None,
    ) -> Response:
        if APPLICATION_ID_PATTERN.fullmatch(application_id) is None:
            return error_page("Review not found", 404)
        form = await read_form(request)
        if not sessions.csrf_ok(request, form):
            return error_page("CSRF token missing or invalid", 403)
        if make is None:
            return error_page(f"{kind} export is not available", 409)
        body, contact = form.get("body", ""), form.get("contact", "")
        try:
            document = await run_in_threadpool(make, application_id, body, contact)
        except ExportRefused as exc:
            # The edited text comes back with the reason, so nothing the person typed is lost.
            content = (
                f"<h1>No {kind} was made</h1>"
                f"<p class='warn' role='alert'>{escape(exc)}</p>"
                + render_editor(
                    application_id,
                    form["csrf_token"],
                    body,
                    contact,
                    tailoring.export_docx is not None,
                )
                + f"<p><a href='/applications/{application_id}'>Back to the review</a></p>"
            )
            return HTMLResponse(page(f"No {kind} was made", content), status_code=409)
        except _CANNOT_EXPORT as exc:
            return error_page(str(exc), 409)
        return _download(document, media_type, f"cover-letter-{application_id}.{kind.lower()}")

    @app.post("/applications/{application_id}/pdf")
    async def pdf(application_id: str, request: Request) -> Response:
        make = None if tailoring is None else tailoring.export
        return await letter_file(application_id, request, "PDF", "application/pdf", make)

    @app.post("/applications/{application_id}/docx")
    async def docx(application_id: str, request: Request) -> Response:
        make = None if tailoring is None else tailoring.export_docx
        return await letter_file(application_id, request, "DOCX", DOCX_TYPE, make)

    @app.get("/applications/{application_id}/cv", response_class=HTMLResponse)
    async def cv(application_id: str, request: Request) -> Response:
        if tailoring is None or tailoring.cv is None:
            return error_page("CV export is not available", 409)
        if APPLICATION_ID_PATTERN.fullmatch(application_id) is None:
            return error_page("Review not found", 404)
        session = sessions.open(request)
        try:
            view, text = await run_in_threadpool(tailoring.cv.draft, application_id)
        except (ExportRefused, *_CANNOT_EXPORT) as exc:
            return error_page(str(exc), 409)
        mine = [item.title for item in view.profile.sections if item.added_by_user]
        added = (
            f"<p class='muted'>Sections added or rewritten by you: {escape(', '.join(mine))}</p>"
            if mine
            else ""
        )
        body = (
            "<h1>Your CV for this posting</h1>"
            f"<p><strong>{escape(view.job.title)}</strong> · {escape(view.job.company)}</p>"
            "<p>Code arranged the sections of your profile for this posting and named the skills it "
            "asks for that a CV section mentions. No skill, number, or sentence was added. Text of "
            "your CV outside the profile's sections is not here; add it if you need it. A download "
            "is refused if the text names a skill or a number your profile and CV do not have.</p>"
            f"{added}"
            + render_cv_editor(application_id, session.csrf_token, text, view.profile.location)
            + f"<p><a href='/applications/{application_id}'>Back to the review</a></p>"
        )
        return sessions.with_cookie(HTMLResponse(page("Your CV", body)), session)

    @app.post("/applications/{application_id}/cv")
    async def cv_file(application_id: str, request: Request) -> Response:
        if APPLICATION_ID_PATTERN.fullmatch(application_id) is None:
            return error_page("Review not found", 404)
        form = await read_form(request, MAX_LONG_FORM_BYTES)
        if not sessions.csrf_ok(request, form):
            return error_page("CSRF token missing or invalid", 403)
        if tailoring is None or tailoring.cv is None:
            return error_page("CV export is not available", 409)
        body, contact = form.get("body", ""), form.get("contact", "")
        kind = form.get("format", "pdf")
        try:
            document = await run_in_threadpool(
                tailoring.cv.execute, application_id, body, contact, kind
            )
        except ExportRefused as exc:
            content = (
                "<h1>No file was made</h1>"
                f"<p class='warn' role='alert'>{escape(exc)}</p>"
                + render_cv_editor(application_id, form["csrf_token"], body, contact)
                + f"<p><a href='/applications/{application_id}'>Back to the review</a></p>"
            )
            return HTMLResponse(page("No file was made", content), status_code=409)
        except _CANNOT_EXPORT as exc:
            return error_page(str(exc), 409)
        media_type = "application/pdf" if kind == "pdf" else DOCX_TYPE
        return _download(document, media_type, f"cv-{application_id}.{kind}")

    @app.api_route("/applications/{application_id}/submit", methods=["GET", "PUT", "PATCH", "DELETE"])
    async def submit_not_post(application_id: str) -> Response:
        return error_page("submitted can only be set by POST from the review form", 405)

    @app.post("/applications/{application_id}/submit")
    async def submit(application_id: str, request: Request) -> Response:
        if APPLICATION_ID_PATTERN.fullmatch(application_id) is None:
            return error_page("Review not found", 404)
        form = await read_form(request)
        if not sessions.csrf_ok(request, form):
            return error_page("CSRF token missing or invalid", 403)
        try:
            # The server's own key: one button, one write for each application.
            approve.execute(application_id, f"submit-{application_id}")
        except ReviewNotFound:
            return error_page("Review not found", 404)
        except (ReviewNotShown, ReviewOutdated, UnreadableReview) as exc:
            return error_page(str(exc), 409)
        except (
            ApplicationNotFound,
            SubmitRequiresUserApproval,
            IllegalTransition,
            InvalidLetter,
            InvalidProfile,
            UnreadableJob,
            UnreadableProfile,
        ) as exc:
            return error_page(str(exc), 409)
        except (MissingIdempotencyKey, IdempotencyConflict, UnreadableIdempotencyRecords) as exc:
            return error_page(str(exc), 409)
        return RedirectResponse(url=f"/applications/{application_id}", status_code=303)

    @app.post("/applications/{application_id}/disregard")
    async def disregard_draft(application_id: str, request: Request) -> Response:
        if APPLICATION_ID_PATTERN.fullmatch(application_id) is None:
            return error_page("Review not found", 404)
        form = await read_form(request)
        if not sessions.csrf_ok(request, form):
            return error_page("CSRF token missing or invalid", 403)
        try:
            disregard.execute(application_id)
        except ReviewNotFound:
            return error_page("Review not found", 404)
        except (ReviewNotShown, ReviewRefused, UnreadableReview) as exc:
            return error_page(str(exc), 409)
        return RedirectResponse(url=f"/applications/{application_id}", status_code=303)

    return app
