"""Layer: adapters.inbound.
Role: What the local web screens share: the page frame, HTML escaping, the Host names they accept,
and one session cookie with its CSRF token.
Depends on: the standard library and FastAPI.
"""

from __future__ import annotations

import html
import re
import secrets
import unicodedata
from dataclasses import dataclass
from typing import Callable
from urllib.parse import parse_qs

from fastapi import Request
from fastapi.responses import Response

COOKIE_NAME = "jobwatch_review"
ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
# No script, no image, no outside request; forms post only to this server.
CONTENT_SECURITY_POLICY = (
    "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
    "frame-ancestors 'none'; base-uri 'none'"
)
# The shape of secrets.token_urlsafe(24).
_SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{32}$")
# Letters and fillers that a browser draws as nothing or as a blank.
_BLANK = frozenset("\u034f\u115f\u1160\u17b4\u17b5\u2800\u3164\uffa0")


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


def _hidden_character(char: str) -> bool:
    if char in "\n\r\t":
        return False
    code = ord(char)
    # Controls, bidi overrides, zero width and tag characters, unusual spaces and blank letters,
    # then the variation selectors.
    category = unicodedata.category(char)
    return (
        category in ("Cc", "Cf", "Zl", "Zp")
        or (category == "Zs" and char != " ")
        or char in _BLANK
        or 0xFE00 <= code <= 0xFE0F
        or 0xE0100 <= code <= 0xE01EF
    )


def visible(value: object) -> str:
    """Write out characters a browser would not show, so a person reads what is really there."""
    return "".join(
        f"[U+{ord(char):04X}]" if _hidden_character(char) else char
        for char in ("" if value is None else str(value))
    )


def sessions_for_port(port: int) -> Sessions:
    """Cookies do not separate ports, so two servers on one machine need two cookie names."""
    return Sessions(f"{COOKIE_NAME}_{port}")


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

    def __init__(self, cookie_name: str = COOKIE_NAME) -> None:
        self._cookie_name = cookie_name
        self._tokens: dict[str, str] = {}
        # Says whether a cookie from before a restart still names something stored.
        self.known: Callable[[str], bool] | None = None

    def open(self, request: Request) -> Session:
        session_id = request.cookies.get(self._cookie_name)
        if session_id and session_id in self._tokens:
            return Session(session_id, self._tokens[session_id], False)
        if session_id and self.known and _SESSION_ID.fullmatch(session_id) and self.known(session_id):
            # Keep the browser's id; the CSRF token is new, so an old page must be reloaded.
            self._tokens[session_id] = secrets.token_urlsafe(32)
            return Session(session_id, self._tokens[session_id], False)
        session_id = secrets.token_urlsafe(24)
        token = secrets.token_urlsafe(32)
        self._tokens[session_id] = token
        return Session(session_id, token, True)

    def with_cookie(self, response: Response, session: Session) -> Response:
        if session.created:
            response.set_cookie(
                self._cookie_name,
                session.id,
                httponly=True,
                samesite="strict",
                secure=False,
                path="/",
            )
        return response

    def csrf_ok(self, request: Request, form: dict[str, str]) -> bool:
        expected = self._tokens.get(request.cookies.get(self._cookie_name) or "")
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
