"""Layer: domain.
Role: Mask personal data that has a recognizable shape, in text that goes into a log or a report.
Depends on: the standard library.

Patterns only. A name, a street address, or a date of birth in plain words is not found, so a
trace must still be built from numbers and names the app chose, not from content.
"""

from __future__ import annotations

import re

_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # user:password@ in a link or a connection string, then a link's query, which often carries
    # tokens.
    # Bounded here and below: an unbounded repeat takes quadratic time on one long word.
    (re.compile(r"(?i)\b([a-z][a-z0-9+.-]{1,20}://)[^\s/'\"@]{1,256}@"), r"\1[credentials]@"),
    (re.compile(r"(?i)\b(https?://[^\s?'\"]{1,500})\?[^\s'\"]+"), r"\1?[query]"),
    (re.compile(r"(?i)\bbearer\s+[a-z0-9._~+/=-]{8,}"), "Bearer [token]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{8,}"), "[token]"),
    (re.compile(r"\b(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{16,}"), "[token]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[token]"),
    # password=..., token: ..., and the same inside a name such as DB_PASSWORD.
    (
        re.compile(
            r"(?i)((?:password|passwd|pwd|secret|token|api[_-]?key)[\"']?\s{0,3}[=:]\s{0,3}[\"']?)"
            r"(?!\[)[^\s\"'&,;]{3,}"
        ),
        r"\1[secret]",
    ),
    (
        re.compile(r"(?i)[\w.+-]{1,64} ?(?:\(at\)|\[at\]) ?[\w-]{1,63}(?:\.[\w-]{1,63})+"),
        "[email]",
    ),
    (re.compile(r"[\w.+-]{1,64}(?:@|%40)[\w-]{1,63}(?:\.[\w-]{1,63})+"), "[email]"),
    # Finnish personal identity code.
    (re.compile(r"\b\d{6}[-+ABCDEFUVWXY]\d{3}[0-9A-Y]\b"), "[national-id]"),
    (re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b"), "[iban]"),
    # A phone number starts with + or 0, which leaves dates and counts alone.
    (re.compile(r"(?<![\w.:-])(?:\+\d|\(?0)(?:[ ()-]{0,2}\d){6,14}(?![\w-])"), "[phone]"),
    # The account name inside a home directory path, single or doubled backslashes.
    (re.compile(r"(?i)([a-z]:[\\/]+users[\\/]+|/home/|/users/)[^\\/\s'\"]+"), r"\1[user]"),
)


def redact(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text
