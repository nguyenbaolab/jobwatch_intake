"""Layer: adapters.outbound.
Role: Read one HTML job page: schema.org JobPosting data first, then the visible page.
Depends on: the standard library, application, and domain.
"""

from __future__ import annotations

import json
import re
from datetime import date
from html.parser import HTMLParser
from typing import Any, Iterator, Optional

from jobwatch_intake.application.import_job_page import JobPage
from jobwatch_intake.domain.job_posting import Language
from jobwatch_intake.domain.language_guess import guess_language

_SKIPPED = {"script", "style", "nav", "header", "footer", "aside", "form", "noscript", "template"}
_BLOCKS = {"p", "div", "li", "br", "tr", "h1", "h2", "h3", "h4", "dl", "ul", "ol",
           "section", "article", "main", "table"}
_LABELS = {
    "company": ("company", "employer", "työnantaja", "yritys", "företag"),
    "location": ("location", "city", "sijainti", "paikkakunta", "ort"),
    "deadline": ("apply by", "deadline", "closing date", "viimeinen hakupäivä", "haku päättyy",
                 "sista ansökningsdag"),
    "published_at": ("published", "posted", "julkaistu", "publicerad"),
}


def _tidy(text: str) -> str:
    lines = (" ".join(line.split()) for line in text.split("\n"))
    return "\n".join(line for line in lines if line)


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lang: Optional[str] = None
        self.canonical: Optional[str] = None
        self.meta: dict[str, str] = {}
        self.json_ld: list[str] = []
        self.heading: list[str] = []
        self.body: list[str] = []
        self.main: list[str] = []
        self._skipped: list[str] = []
        self._main = 0
        self._h1 = False
        self._h1_seen = False
        self._json = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        values = {name: value or "" for name, value in attrs}
        if tag == "html":
            self.lang = values.get("lang") or None
        elif tag == "link" and values.get("rel") == "canonical":
            self.canonical = values.get("href") or None
        elif tag == "meta":
            key = values.get("property") or values.get("name")
            if key:
                self.meta.setdefault(key.lower(), values.get("content", ""))
        elif tag == "script" and values.get("type") == "application/ld+json":
            self._json = True
            self.json_ld.append("")
        if tag in _SKIPPED:
            self._skipped.append(tag)
        if tag in ("main", "article"):
            self._main += 1
        if tag == "h1" and not self._h1_seen:
            self._h1 = True
        if tag in _BLOCKS or tag == "dt":
            self._add("\n")
        elif tag in ("dd", "td"):
            self._add(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._json = False
        if tag in self._skipped:
            while self._skipped.pop() != tag:
                pass
        if tag in ("main", "article"):
            self._main = max(0, self._main - 1)
        if tag == "h1" and self._h1:
            self._h1, self._h1_seen = False, True
        if tag == "dt":
            # A term and its description read as "term: description".
            self._add(": ")
        elif tag in _BLOCKS or tag == "dd":
            self._add("\n")

    def handle_data(self, data: str) -> None:
        if self._json:
            self.json_ld[-1] += data
            return
        if self._h1:
            self.heading.append(data)
        # Line breaks in the source are not line breaks on the page.
        self._add(data.replace("\r", " ").replace("\n", " "))

    def _add(self, text: str) -> None:
        if self._h1 and text == "\n":
            # A heading that is never closed still keeps its words apart.
            self.heading.append(" ")
        if not self._skipped:
            self.body.append(text)
            if self._main:
                self.main.append(text)


def _read(html: str) -> _Page:
    page = _Page()
    page.feed(html)
    page.close()
    return page


def _walk(value: Any) -> Iterator[dict]:
    if isinstance(value, dict):
        yield value
        yield from _walk(value.get("@graph"))
    elif isinstance(value, list):
        for item in value:
            yield from _walk(item)


def _structured(blocks: list[str]) -> dict:
    for block in blocks:
        try:
            data = json.loads(block)
            for item in _walk(data):
                kind = item.get("@type")
                if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
                    return item
        except (ValueError, RecursionError):
            continue
    return {}


def _string(value: Any) -> Optional[str]:
    return " ".join(value.split()) or None if isinstance(value, str) else None


def _first(value: Any) -> Any:
    if isinstance(value, list):
        return value[0] if value else None
    return value


def _nested(value: Any, *keys: str) -> Optional[str]:
    for key in keys:
        value = _first(value)
        if not isinstance(value, dict):
            break
        value = value.get(key)
    return _string(_first(value))


def _date(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    try:
        if match := re.match(r"^\s*(\d{4})-(\d{2})-(\d{2})", value):
            return date(int(match[1]), int(match[2]), int(match[3]))
        if match := re.match(r"^\s*(\d{1,2})\.(\d{1,2})\.(\d{4})", value):
            return date(int(match[3]), int(match[2]), int(match[1]))
    except ValueError:
        return None
    return None


def _labelled(text: str, field: str) -> Optional[str]:
    for line in text.split("\n"):
        label, colon, value = line.partition(":")
        if colon and label.strip().lower() in _LABELS[field] and value.strip():
            return value.strip()
    return None


def _language(declared: Optional[str], text: str) -> Optional[str]:
    code = (declared or "").split("-")[0].lower()
    guessed = guess_language(text)
    # Site templates often say "en" around a Finnish posting, so the words win when they are clear.
    if guessed is not None:
        return guessed.value
    return code if code in {item.value for item in Language} else None


class HtmlJobPageParser:
    def parse(self, html: str) -> JobPage:
        page = _read(html)
        data = _structured(page.json_ld)
        whole = _tidy("".join(page.body))
        described = data.get("description")
        text = _tidy("".join(_read(described).body)) if isinstance(described, str) else ""
        text = text or _tidy("".join(page.main)) or whole
        url = _string(data.get("url")) or page.canonical or page.meta.get("og:url")
        return JobPage(
            title=_string(data.get("title"))
            or _string("".join(page.heading))
            or _string(page.meta.get("og:title")),
            company=_nested(data.get("hiringOrganization"), "name")
            or _string(data.get("hiringOrganization"))
            or _labelled(whole, "company"),
            location=_nested(data.get("jobLocation"), "address", "addressLocality")
            or _labelled(whole, "location"),
            url=url if url and url.startswith(("http://", "https://")) else None,
            language=_language(_string(data.get("inLanguage")) or page.lang, text),
            published_at=_date(_string(data.get("datePosted")) or _labelled(whole, "published_at")),
            deadline=_date(_string(data.get("validThrough")) or _labelled(whole, "deadline")),
            text=text,
        )
