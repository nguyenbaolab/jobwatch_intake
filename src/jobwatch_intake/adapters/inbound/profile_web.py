"""Layer: adapters.inbound.
Role: The profile screen: read and edit skills, languages, and CV sections, and see which skills each
saved posting asks for that the profile has or lacks. Every write needs the session's CSRF token.
Depends on: the standard library, application, domain, FastAPI, and web_common.
"""

from __future__ import annotations

import re
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from jobwatch_intake.adapters.inbound.web_common import (
    MAX_LONG_FORM_BYTES,
    Sessions,
    error_page,
    escape,
    page,
    read_form,
)
from jobwatch_intake.application.edit_profile import EditProfile
from jobwatch_intake.application.load_profile import LoadProfile
from jobwatch_intake.application.match_profile import JobMatch, MatchJobs
from jobwatch_intake.application.ports import UnreadableJob, UnreadableProfile
from jobwatch_intake.domain.gold_label import Level
from jobwatch_intake.domain.letter import find_skill
from jobwatch_intake.domain.profile import (
    MAX_TITLE_CHARS,
    InvalidProfile,
    Profile,
    SectionKind,
    SpokenLanguage,
)

_LEVELS = (Level.basic, Level.good, Level.fluent, Level.native)


class BadInput(Exception):
    """A field of a form cannot be read."""


def _skills(text: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in re.split(r"[,\n]", text) if item.strip())


def _languages(text: str) -> tuple[SpokenLanguage, ...]:
    found = []
    for line in text.splitlines():
        if not line.strip():
            continue
        name, _, level = line.partition(":")
        level = level.strip().lower()
        if level not in [item.value for item in _LEVELS]:
            raise BadInput(f'write each language as "name: basic, good, fluent, or native": {line}')
        found.append(SpokenLanguage(name.strip().lower(), Level(level)))
    return tuple(found)


def _token(token: str) -> str:
    return f"<input type='hidden' name='csrf_token' value='{escape(token)}'>"


def _section_form(token: str, section_id: str, kind: str, title: str, text: str) -> str:
    options = "".join(
        f"<option value='{item.value}'{' selected' if item.value == kind else ''}>{item.value}</option>"
        for item in SectionKind
    )
    delete = (
        "<form class='danger' method='post' action='/profile/sections/delete'>"
        f"{_token(token)}<input type='hidden' name='section_id' value='{escape(section_id)}'>"
        "<button type='submit'>Delete this section</button></form>"
        if section_id
        else ""
    )
    return (
        "<form class='primary' method='post' action='/profile/sections'>"
        f"{_token(token)}<input type='hidden' name='section_id' value='{escape(section_id)}'>"
        f"<p><label>Kind <select name='kind'>{options}</select></label></p>"
        "<p><label>Title<br>"
        f"<input name='title' size='60' maxlength='{MAX_TITLE_CHARS}' value='{escape(title)}' required></label></p>"
        "<p><label>Text<br>"
        f"<textarea name='text' rows='5' maxlength='8000' required>\n{escape(text)}</textarea>"
        "</label></p>"
        f"<button type='submit'>{'Save' if section_id else 'Add section'}</button></form>{delete}"
    )


def _matches(matches: tuple[JobMatch, ...]) -> str:
    rows = []
    for match in matches:
        job = match.job
        missing = list(match.missing) + [f"{name} (language)" for name in match.missing_languages]
        note = (
            "<br><span class='muted'>Short listing: not enough to write a letter or a CV. "
            f"<a href='/mail#{escape(job.id)}'>Paste the description</a></span>"
            if job.summary_only
            else ""
        )
        rows.append(
            "<tr>"
            f"<td>{escape(job.title)}<br><span class='muted'>{escape(job.company)}</span>{note}</td>"
            f"<td data-label='Match'>{escape(', '.join(match.matched) or 'none found')}</td>"
            f"<td data-label='Missing'>{escape(', '.join(missing) or 'none found')}</td>"
            f"<td data-label='Read from'>{escape(match.source)}</td></tr>"
        )
    return (
        "<table class='stack'><thead><tr><th>Posting</th><th>Skills you list</th>"
        "<th>Skills you do not list</th><th>Read from</th></tr></thead>"
        f"<tbody>{''.join(rows) or '<tr><td colspan=4>No saved postings yet.</td></tr>'}</tbody></table>"
    )


_MINE = " <span class='badge'>added by you</span>"


def _added_outside_cv(profile: Profile) -> str:
    """Skills and languages the person listed that the original CV does not mention."""
    names = [*profile.skills, *(item.name for item in profile.languages)]
    added = [name for name in names if find_skill(name, profile.cv_text) is None]
    if not added:
        return ""
    return f"<p>Not in your original CV:{_MINE} {escape(', '.join(added))}</p>"


def render_profile(profile: Profile, matches: tuple[JobMatch, ...], token: str) -> str:
    languages = "\n".join(f"{item.name}: {item.level.value}" for item in profile.languages)
    sections = "".join(
        f"<section><h3>{escape(section.title)} <span class='muted'>({section.kind.value})</span>"
        f"{_MINE if section.added_by_user else ''}</h3>"
        f"{_section_form(token, section.id, section.kind.value, section.title, section.text)}</section>"
        for section in profile.sections
    )
    body = (
        "<h1>Your profile</h1>"
        f"<p>{escape(profile.display_name)}</p>"
        "<p class='warn'>Write only what is true. Letters and CVs are arranged from the sections "
        "below, so a skill that no section mentions is never put in them. Your original CV is kept unchanged. Saving a change makes "
        "earlier reviews out of date: prepare them again.</p>"
        "<h2>Match with saved postings</h2>"
        f"{_matches(matches)}"
        "<h2>Skills and languages</h2>"
        f"{_added_outside_cv(profile)}"
        "<form class='primary' method='post' action='/profile/basics'>"
        f"{_token(token)}"
        "<p><label>Skills, one per line or separated by commas<br>"
        f"<textarea name='skills' rows='6' maxlength='4000'>\n{escape(chr(10).join(profile.skills))}"
        "</textarea></label></p>"
        "<p><label>Languages, one per line as name: level (basic, good, fluent, native)<br>"
        f"<textarea name='languages' rows='4' maxlength='1000'>\n{escape(languages)}</textarea>"
        "</label></p>"
        "<p><label>Years of experience <input type='number' name='years' min='0' max='30' "
        f"value='{profile.years_experience}'></label></p>"
        "<p><label>City <input name='location' maxlength='100' "
        f"value='{escape(profile.location)}'></label></p>"
        "<button type='submit'>Save skills and languages</button></form>"
        "<h2>CV sections: experience, projects, and the rest</h2>"
        f"{sections}"
        f"<section><h3>Add a section</h3>{_section_form(token, '', 'project', '', '')}</section>"
    )
    return page("Your profile", body, current="/profile")


def add_profile_routes(
    app: FastAPI,
    sessions: Sessions,
    *,
    load: LoadProfile,
    edit: EditProfile,
    match: MatchJobs,
) -> None:
    @app.get("/profile", response_class=HTMLResponse)
    def show(request: Request) -> Response:
        session = sessions.open(request)
        try:
            profile = load.execute()
            matches = match.execute(profile)
        except (UnreadableProfile, InvalidProfile) as exc:
            return error_page(
                f"{exc}. Make a profile with: python -m jobwatch_intake import-cv <your CV> --data data",
                409,
            )
        except (UnreadableJob, OSError) as exc:
            return error_page(exc, 409)
        return sessions.with_cookie(
            HTMLResponse(render_profile(profile, matches, session.csrf_token)), session
        )

    async def write(request: Request, change: Callable[[dict[str, str]], object]) -> Response:
        form = await read_form(request, MAX_LONG_FORM_BYTES)
        if not sessions.csrf_ok(request, form):
            return error_page("CSRF token missing or invalid", 403)
        try:
            await run_in_threadpool(change, form)
        except (BadInput, InvalidProfile) as exc:
            # What was typed comes back, so it can be copied into the form again.
            typed = "".join(
                f"<h3>{escape(name)}</h3><pre>{escape(value)}</pre>"
                for name, value in form.items()
                if name in ("skills", "languages", "title", "text") and value
            )
            body = (
                "<h1>Not saved</h1>"
                f"<p class='warn' role='alert'>{escape(exc)}</p>{typed}"
                "<p><a href='/profile'>Back to the profile</a></p>"
            )
            return HTMLResponse(page("Not saved", body, current="/profile"), status_code=422)
        except (UnreadableProfile, OSError) as exc:
            return error_page(exc, 409)
        return RedirectResponse("/profile", status_code=303)

    @app.post("/profile/basics")
    async def basics(request: Request) -> Response:
        def change(form: dict[str, str]) -> None:
            try:
                years = int(form.get("years", ""))
            except ValueError as exc:
                raise BadInput("years of experience must be a whole number") from exc
            edit.basics(
                _skills(form.get("skills", "")),
                _languages(form.get("languages", "")),
                years,
                form.get("location", ""),
            )

        return await write(request, change)

    @app.post("/profile/sections")
    async def section(request: Request) -> Response:
        def change(form: dict[str, str]) -> None:
            try:
                kind = SectionKind(form.get("kind", ""))
            except ValueError as exc:
                raise BadInput("choose the kind of the section") from exc
            edit.section(
                form.get("section_id", ""), kind, form.get("title", ""), form.get("text", "")
            )

        return await write(request, change)

    @app.post("/profile/sections/delete")
    async def delete(request: Request) -> Response:
        return await write(
            request, lambda form: edit.delete_section(form.get("section_id", ""))
        )
