"""Layer: adapters.inbound.
Role: The /data page and the export-data and delete-data commands: what is stored about the user,
a zip of it, and deleting it after the person types the confirmation word.
Depends on: the standard library, application, FastAPI, and web_common.
"""

from __future__ import annotations

import argparse
import io
import sys
import zipfile
from contextlib import nullcontext
from pathlib import Path
from typing import Callable, ContextManager, Sequence

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, Response

from jobwatch_intake.adapters.inbound.web_common import (
    Sessions,
    error_page,
    escape,
    page,
    read_form,
)
from jobwatch_intake.application.user_data import (
    CONFIRM_WORD,
    DataGroup,
    Deletion,
    DeleteUserData,
    DescribeUserData,
    ExportUserData,
    NotConfirmed,
    UserDataError,
    UserDataSource,
)

OUTSIDE = (
    "Not reached from here: files you imported from (your CV file, saved pages, alert emails), "
    ".env, a database filled by sql-load, stored chat rows when the server runs without "
    "--checkpoint, and anything a model server has already received."
)
# Yields False when something is still running and deleting now could bring data back.
Quiet = Callable[[], ContextManager[bool]]


def make_zip(files: Sequence[tuple[str, bytes]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files:
            archive.writestr(name, content)
    return buffer.getvalue()


def _rows(groups: Sequence[DataGroup]) -> str:
    return "".join(
        f"<tr><td>{escape(group.name)}</td><td>{escape(group.count)}</td></tr>" for group in groups
    ) or "<tr><td colspan=2>Nothing is stored.</td></tr>"


def _table(groups: Sequence[DataGroup]) -> str:
    return f"<table><thead><tr><th>What</th><th>Items</th></tr></thead><tbody>{_rows(groups)}</tbody></table>"


def render_data(groups: Sequence[DataGroup], token: str, message: str = "") -> str:
    hidden = f"<input type='hidden' name='csrf_token' value='{escape(token)}'>"
    flash = f"<p class='warn'>{escape(message)}</p>" if message else ""
    return page(
        "Your data",
        "<h1>Your data</h1>"
        f"{flash}{_table(groups)}<p class='muted'>{escape(OUTSIDE)}</p>"
        "<section><h2>Export</h2><p>A zip file with everything listed above, including your CV.</p>"
        f"<form class='primary' method='post' action='/data/export'>{hidden}"
        "<button type='submit'>Export my data</button></form></section>"
        "<section class='warn danger-zone'><h2>Delete</h2><p>This removes everything listed above. It cannot "
        "be undone, so export first if you may want it back.</p>"
        f"<form class='delete' method='post' action='/data/delete'>{hidden}"
        f"<p><label>Type {CONFIRM_WORD} to confirm: <input name='confirm' autocomplete='off'>"
        "</label></p><button type='submit'>Delete my data</button></form></section>",
        current="/data",
    )


def render_deleted(result: Deletion) -> str:
    left = "".join(f"<li>{escape(note)}</li>" for note in result.left)
    return page(
        "Your data was deleted",
        f"<h1>Your data was deleted</h1>{_table(result.removed)}"
        f"{f'<ul>{left}</ul>' if left else ''}"
        f"<p class='muted'>{escape(OUTSIDE)}</p><p><a href='/data'>Your data</a></p>",
        current="/data",
    )


def add_data_routes(
    app: FastAPI,
    sessions: Sessions,
    sources: Sequence[UserDataSource],
    quiet: Quiet = lambda: nullcontext(True),
) -> None:
    """Call it before /mcp is mounted. The handlers are async, so no tool call runs in between."""

    def show_page(request: Request, message: str = "", status: int = 200) -> Response:
        session = sessions.open(request)
        try:
            groups = DescribeUserData(sources).execute()
        except UserDataError as exc:
            return error_page(f"Your data cannot be listed: {exc}", 503)
        html = render_data(groups, session.csrf_token, message)
        return sessions.with_cookie(HTMLResponse(html, status_code=status), session)

    @app.get("/data", response_class=HTMLResponse)
    async def show(request: Request) -> Response:
        return show_page(request)

    async def _not_post() -> Response:
        return error_page("this action takes a POST from the data page", 405)

    # Without these a GET would fall through to the MCP app mounted at the root.
    for path in ("/data/export", "/data/delete"):
        app.add_api_route(path, _not_post, methods=["GET", "PUT", "PATCH", "DELETE"])

    @app.post("/data/export")
    async def export(request: Request) -> Response:
        if not sessions.csrf_ok(request, await read_form(request)):
            return error_page("CSRF token missing or invalid", 403)
        try:
            body = make_zip(ExportUserData(sources).execute())
        except UserDataError as exc:
            return error_page(f"Nothing was exported: {exc}", 503)
        return Response(
            body,
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="jobwatch-my-data.zip"'},
        )

    @app.post("/data/delete")
    async def delete(request: Request) -> Response:
        form = await read_form(request)
        if not sessions.csrf_ok(request, form):
            return error_page("CSRF token missing or invalid", 403)
        with quiet() as idle:
            if not idle:
                message = "A chat turn is still running, so nothing was deleted. Try again."
                return show_page(request, message, 409)
            try:
                result = DeleteUserData(sources).execute(form.get("confirm", ""))
            except NotConfirmed as exc:
                return show_page(request, f"{exc}.", 400)
            except UserDataError as exc:
                return show_page(request, f"Not everything was deleted: {exc}", 503)
        return HTMLResponse(render_deleted(result))


MakeSources = Callable[[Path, bool], Sequence[UserDataSource]]


def _parser(name: str, description: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=name, description=description)
    parser.add_argument("--data", type=Path, required=True, help="your data directory")
    parser.add_argument(
        "--checkpoint",
        action="store_true",
        help="include the chat stored in the PostgreSQL database of JOBWATCH_CHECKPOINT_*",
    )
    return parser


def _sources(make_sources: MakeSources, args: argparse.Namespace) -> Sequence[UserDataSource]:
    if not args.data.is_dir():
        raise UserDataError(f"--data directory does not exist: {args.data}")
    return make_sources(args.data, args.checkpoint)


def run_export_data(argv: list[str], *, make_sources: MakeSources) -> int:
    parser = _parser("export-data", "Write everything stored about you to one zip file.")
    parser.add_argument("--out", type=Path, required=True, help="the zip file to create")
    args = parser.parse_args(argv)
    try:
        files = ExportUserData(_sources(make_sources, args)).execute()
        content = make_zip(files)
        # "x": an existing file is never overwritten.
        with args.out.open("xb") as handle:
            handle.write(content)
    except FileExistsError:
        print(f"{args.out} already exists; choose another name.", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"Nothing was exported: {exc}", file=sys.stderr)
        return 1
    print(f"Wrote {len(files)} file(s) to {args.out}. It holds personal data.")
    return 0


def run_delete_data(argv: list[str], *, make_sources: MakeSources) -> int:
    parser = _parser("delete-data", "Delete everything stored about you. Stop the app first.")
    parser.add_argument(
        "--confirm", default="", help=f"type {CONFIRM_WORD}; without it nothing is deleted"
    )
    args = parser.parse_args(argv)
    try:
        sources = _sources(make_sources, args)
        groups = DescribeUserData(sources).execute()
        for group in groups:
            print(f"{group.name}: {group.count}")
        if not groups:
            print("Nothing is stored.")
        if args.confirm != CONFIRM_WORD:
            print(f"Nothing was deleted. To delete, add --confirm {CONFIRM_WORD}", file=sys.stderr)
            return 2
        result = DeleteUserData(sources).execute(args.confirm)
    except Exception as exc:
        print(f"Not everything was deleted: {exc}", file=sys.stderr)
        return 1
    print("Deleted.")
    for note in (*result.left, OUTSIDE):
        print(note)
    return 0
