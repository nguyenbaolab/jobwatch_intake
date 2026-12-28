"""Layer: adapters.inbound.
Role: What the local web screens share: the page frame, HTML escaping, the Host names they accept,
and one session cookie with its CSRF token.
Depends on: the standard library and FastAPI.
"""

from __future__ import annotations

import html
import secrets
from dataclasses import dataclass
from urllib.parse import parse_qs

from fastapi import Request
from fastapi.responses import Response

COOKIE_NAME = "jobwatch_review"
ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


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


def page(title: str, body: str) -> str:
    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        f"<title>{escape(title)}</title>"
        "<style>"
        "body{font-family:Georgia,serif;max-width:960px;margin:2rem auto;padding:0 1rem;line-height:1.45;}"
        "pre,blockquote{white-space:pre-wrap;overflow-wrap:anywhere;background:#f6f4ef;padding:0.75rem;border:1px solid #ddd;}"
        "table{border-collapse:collapse;width:100%;margin:0.5rem 0 1.25rem;}"
        "th,td{border:1px solid #ccc;padding:0.4rem 0.5rem;vertical-align:top;text-align:left;}"
        ".warn{background:#fff4d6;border:1px solid #e0c36a;padding:0.75rem;}"
        ".muted{color:#444;}"
        ".turn{border-top:2px solid #ccc;margin-top:1.5rem;}"
        "textarea{width:100%;box-sizing:border-box;font:inherit;}"
        "form.inline{display:inline;}"
        "button{font-size:1rem;padding:0.4rem 0.8rem;margin-right:0.5rem;}"
        "</style></head><body>"
        f"{body}</body></html>"
    )


@dataclass(frozen=True)
class Session:
    id: str
    csrf_token: str
    created: bool


class Sessions:
    """CSRF tokens in memory, one per browser. Both screens use the same object and cookie."""

    def __init__(self) -> None:
        self._tokens: dict[str, str] = {}

    def open(self, request: Request) -> Session:
        session_id = request.cookies.get(COOKIE_NAME)
        if session_id and session_id in self._tokens:
            return Session(session_id, self._tokens[session_id], False)
        session_id = secrets.token_urlsafe(24)
        token = secrets.token_urlsafe(32)
        self._tokens[session_id] = token
        return Session(session_id, token, True)

    def with_cookie(self, response: Response, session: Session) -> Response:
        if session.created:
            response.set_cookie(
                COOKIE_NAME,
                session.id,
                httponly=True,
                samesite="strict",
                secure=False,
                path="/",
            )
        return response

    def csrf_ok(self, request: Request, form: dict[str, str]) -> bool:
        expected = self._tokens.get(request.cookies.get(COOKIE_NAME) or "")
        given = form.get("csrf_token", "")
        if not expected or not given:
            return False
        if not expected.isascii() or not given.isascii():
            return False
        return secrets.compare_digest(expected, given)


async def read_form(request: Request) -> dict[str, str]:
    raw = (await request.body()).decode("utf-8", errors="replace")
    parsed = parse_qs(raw, keep_blank_values=True)
    return {key: values[0] if values else "" for key, values in parsed.items()}
