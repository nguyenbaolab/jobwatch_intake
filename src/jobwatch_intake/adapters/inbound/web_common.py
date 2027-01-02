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

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, Response

COOKIE_NAME = "jobwatch_review"
ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
# No script, no image, no outside request; forms post only to this server.
CONTENT_SECURITY_POLICY = (
    "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
    "frame-ancestors 'none'; base-uri 'none'"
)
# The largest real form is a chat message of 4000 characters, at most 36 kB when encoded.
MAX_FORM_BYTES = 100_000
# For a long pasted text. Vietnamese takes up to nine bytes a letter when a form encodes it.
MAX_LONG_FORM_BYTES = 200_000
MAX_FORM_FIELDS = 20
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


# One stylesheet for every page, inline: the policy above allows no file and no outside request.
_STYLE = """
:root{color-scheme:light;--bg:#f4f6f8;--card:#fff;--text:#17212b;--muted:#4b5866;--line:#d9e0e7;
--soft:#f7f9fb;--primary:#0f766e;--primary-dark:#115e59;--primary-soft:#e6f4f2;
--warn-bg:#fff6dc;--warn-line:#d9a520;--danger:#b42318;--danger-soft:#fdecea;--radius:10px;}
*{box-sizing:border-box;}
html{-webkit-text-size-adjust:100%;text-size-adjust:100%;}
body{margin:0;background:var(--bg);color:var(--text);line-height:1.55;font-size:1rem;
font-family:system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;}
a{color:var(--primary);text-underline-offset:2px;}
a:hover{color:var(--primary-dark);}
:focus-visible{outline:3px solid var(--primary);outline-offset:2px;}
.top{background:var(--card);border-bottom:1px solid var(--line);}
.bar{max-width:60rem;margin:0 auto;padding:0.5rem 1rem;display:flex;flex-wrap:wrap;
align-items:center;justify-content:space-between;gap:0.25rem 1rem;}
.brand{font-weight:700;font-size:1.125rem;color:var(--primary-dark);letter-spacing:-0.01em;}
nav{display:flex;flex-wrap:wrap;gap:0.25rem;}
nav a{display:inline-flex;align-items:center;min-height:44px;padding:0 0.75rem;border-radius:8px;
color:var(--muted);font-weight:600;text-decoration:none;}
nav a:hover{background:var(--soft);}
nav a[aria-current]{background:var(--primary-soft);color:var(--primary-dark);}
main{max-width:60rem;margin:0 auto;padding:1.5rem 1rem 4rem;}
h1{font-size:1.75rem;line-height:1.2;letter-spacing:-0.02em;margin:0 0 0.5rem;}
h2{font-size:1.25rem;line-height:1.3;margin:1.5rem 0 0.75rem;}
h3{font-size:1.05rem;margin:1.25rem 0 0.5rem;}
p{margin:0 0 0.75rem;max-width:72ch;}
section,.card{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);
padding:1.25rem;margin:1rem 0;scroll-margin-top:0.75rem;}
section>:first-child,.card>:first-child{margin-top:0;}
section>:last-child,.card>:last-child{margin-bottom:0;}
.warn{background:var(--warn-bg);border:1px solid var(--warn-line);border-left-width:5px;
border-radius:8px;padding:0.875rem 1rem;margin:1rem 0;}
.warn>:last-child{margin-bottom:0;}
td.warn{margin:0;border-radius:0;}
.danger-zone{background:var(--danger-soft);border-color:var(--danger);}
.muted{color:var(--muted);font-size:0.9375rem;}
pre,blockquote{white-space:pre-wrap;overflow-wrap:anywhere;background:var(--soft);
border:1px solid var(--line);border-radius:8px;padding:0.75rem 0.875rem;margin:0.5rem 0;}
pre,code{font-family:ui-monospace,"Cascadia Mono",Consolas,Menlo,monospace;}
pre{font-size:0.875rem;}
code{background:var(--soft);border:1px solid var(--line);border-radius:6px;padding:0.1rem 0.35rem;
font-size:0.875rem;overflow-wrap:anywhere;}
blockquote{border-width:0 0 0 4px;border-color:var(--primary);border-radius:0 8px 8px 0;}
.doc pre{font-family:inherit;font-size:1rem;padding:1.25rem;}
table{border-collapse:separate;border-spacing:0;width:100%;margin:0.75rem 0 1rem;
background:var(--card);border:1px solid var(--line);border-radius:8px;overflow:hidden;}
th,td{border-bottom:1px solid var(--line);padding:0.625rem 0.75rem;vertical-align:top;
text-align:left;overflow-wrap:break-word;}
thead th{background:var(--soft);color:var(--muted);font-size:0.875rem;}
tbody tr:last-child>*{border-bottom:0;}
td blockquote,td pre{margin:0;}
.kv th{width:14rem;background:var(--soft);}
.badge{display:inline-block;padding:0.1rem 0.6rem;border-radius:999px;font-size:0.875rem;
font-weight:600;background:#e8edf2;color:var(--text);white-space:nowrap;}
.badge-submitted,.badge-ok{background:#dcf3e4;color:#14532d;}
.badge-draft{background:var(--primary-soft);color:var(--primary-dark);}
.jump{margin:0.75rem 0;}
.jump a{padding:0 0.75rem;min-height:40px;background:var(--card);border:1px solid var(--line);}
.score strong{font-size:2rem;line-height:1;color:var(--primary-dark);}
button{font:inherit;font-weight:600;min-height:44px;padding:0.5rem 1.25rem;border-radius:8px;
border:1px solid #8795a4;background:var(--card);color:var(--text);cursor:pointer;
touch-action:manipulation;transition:background-color .15s,border-color .15s;}
button:hover{background:#eef2f5;}
.primary button{background:var(--primary);border-color:var(--primary);color:#fff;}
.primary button:hover{background:var(--primary-dark);}
.danger button{border-color:var(--danger);color:var(--danger);}
.danger button:hover{background:var(--danger-soft);}
.delete button{background:var(--danger);border-color:var(--danger);color:#fff;}
.delete button:hover{background:#8f1c13;}
form{margin:0.75rem 0;}
form.inline{display:inline-block;margin:0.25rem 0.75rem 0.25rem 0;}
textarea,select,input:not([type=hidden]){font:inherit;color:inherit;background:var(--card);
border:1px solid #8795a4;border-radius:8px;padding:0.6rem 0.75rem;}
textarea{width:100%;resize:vertical;}
input:not([type=hidden]){min-height:44px;max-width:100%;}
summary{cursor:pointer;min-height:32px;font-weight:600;color:var(--muted);}
.turn{border-top:4px solid var(--primary);}
.turn>pre{font-family:inherit;font-size:1rem;}
.turn>pre.said{background:var(--primary-soft);border-color:#bfe0db;}
.turn details pre{max-height:24rem;overflow:auto;}
.calls{padding-left:1.25rem;}
.calls li{margin:0.5rem 0;}
.commands{list-style:none;padding:0;display:flex;flex-wrap:wrap;gap:0.5rem;}
@media (max-width:640px){
main{padding:1rem 0.75rem 3rem;}
h1{font-size:1.5rem;}
section,.card{padding:1rem 0.875rem;}
.bar{padding:0.5rem 0.75rem;}
.bar nav{width:100%;justify-content:space-between;}
.bar nav a{padding:0 0.6rem;}
.calls{padding-left:1.1rem;}
button,form.inline{width:100%;}
input:not([type=hidden]){width:100%;margin-top:0.25rem;}
table.stack,.stack tbody,.stack tr,.stack td,.stack th{display:block;width:100%;}
.stack thead{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);}
.stack tr{border-bottom:1px solid var(--line);padding:0.5rem 0;}
.stack tbody tr:last-child{border-bottom:0;}
.stack td,.stack th{border:0;padding:0.25rem 0.75rem;background:none;}
.kv th{width:100%;color:var(--muted);font-size:0.875rem;}
.stack td:empty{display:none;}
.stack td[data-label]::before{content:attr(data-label) ": ";font-weight:600;color:var(--muted);}
}
@media (prefers-reduced-motion:reduce){*{transition:none!important;}}
"""
_NAV = (
    ("/", "Reviews"),
    ("/profile", "Profile"),
    ("/mail", "Job alerts"),
    ("/chat", "Chat"),
    ("/usage", "Usage"),
    ("/data", "Your data"),
)


def page(title: str, body: str, current: str = "") -> str:
    """The frame of every page. current is the path of the menu entry to highlight."""
    current_mark = " aria-current='page'"
    links = "".join(
        f"<a href='{path}'{current_mark if path == current else ''}>{label}</a>"
        for path, label in _NAV
    )
    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{escape(title)}</title><style>{_STYLE}</style></head><body>"
        "<header class='top'><div class='bar'><span class='brand'>Jobwatch</span>"
        f"<nav aria-label='Main'>{links}</nav></div></header>"
        f"<main>{body}</main></body></html>"
    )


def error_page(message: object, status_code: int, title: str = "Cannot do this") -> Response:
    """A refusal a person can read and leave. The message is shown as text."""
    body = f"<h1>{escape(title)}</h1><p class='warn' role='alert'>{escape(message)}</p>"
    if status_code == 403:
        body += "<p>Go back, reload the page, and try again. Nothing was changed.</p>"
    return HTMLResponse(page(title, body), status_code=status_code)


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


async def read_form(request: Request, limit: int = MAX_FORM_BYTES) -> dict[str, str]:
    """The fields of a posted form. A body too large for any of the forms is refused unread."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            raise HTTPException(413, "the form is too large")
    raw = body.decode("utf-8", errors="replace")
    try:
        parsed = parse_qs(raw, keep_blank_values=True, max_num_fields=MAX_FORM_FIELDS)
    except ValueError as exc:
        raise HTTPException(413, "the form has too many fields") from exc
    return {key: values[0] if values else "" for key, values in parsed.items()}
