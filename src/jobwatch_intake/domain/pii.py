"""Layer: domain.
Role: Mask personal data that has a recognizable shape, in text that goes into a log or a report.
Depends on: the standard library.

Patterns only. A name, a street address, or a date of birth in plain words is not found, so a
trace must still be built from numbers and names the app chose, not from content.
"""

from __future__ import annotations

import re

_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # user:password@ in a link, then the query string, which often carries tokens.
    # Bounded here and below: an unbounded repeat takes quadratic time on one long word.
    (re.compile(r"(?i)\b(https?://)[^\s/'\"@]{1,256}@"), r"\1[credentials]@"),
    (re.compile(r"(?i)\b(https?://[^\s?'\"]{1,500})\?[^\s'\"]+"), r"\1?[query]"),
    (re.compile(r"(?i)\bbearer\s+[a-z0-9._~+/=-]{8,}"), "Bearer [token]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{8,}"), "[token]"),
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
