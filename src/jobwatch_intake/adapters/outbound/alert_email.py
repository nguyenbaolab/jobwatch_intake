"""Layer: adapters.outbound.
Role: Read one job-alert email and split it into postings.
Depends on: the standard library, application, and domain.

The email is untrusted data. It is only read as text: nothing in it is run, and no link is opened.
LinkedIn, ITviec, and TopCV digests are read by job_digest. Two other layouts are recognized (see
docs/GUIDE.md, "Job alerts by email"); anything else is counted as not recognized instead of being
guessed at.
"""

from __future__ import annotations

import re
from datetime import date
from email import message_from_bytes, policy
from email.message import EmailMessage
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from jobwatch_intake.adapters.outbound.job_digest import split_html_digest, split_text_digest
from jobwatch_intake.application.ingest_alerts import AlertPosting, MailError, ParsedMail, RawMail
from jobwatch_intake.domain.language_guess import guess_language

MAX_MAIL_BYTES = 2_000_000
MAX_POSTINGS = 50
MAX_TEXT_CHARS = 20_000
MAX_COMPANY_CHARS = 60

_URL = re.compile(r"https?://[^\s<>\"'()\[\]]+")
_RULE_LINE = re.compile(r"^(?:[-=_~]{3,}|\*(?:\s*\*){2,})$")
_FOOTER = re.compile(
    r"unsubscribe|you are receiving this|manage (?:your )?(?:job )?alerts?|email preferences|"
    r"peruuta tilaus",
    re.IGNORECASE,
)
_LABELS = {
    "title": ("title", "job title", "position", "tehtävä", "työtehtävä", "otsikko"),
    "company": ("company", "employer", "yritys", "työnantaja"),
    "location": ("location", "city", "sijainti", "paikkakunta"),
    "deadline": ("deadline", "apply by", "hakuaika päättyy", "haku päättyy"),
    "language": ("language", "kieli"),
    "url": ("link", "url", "apply", "linkki"),
}
_LABEL_OF = {word: name for name, words in _LABELS.items() for word in words}
_LABELLED = re.compile(r"^([^:]{2,30}):\s*(.*)$")
# "Company · Location". A plain hyphen counts only with spaces around it.
_COMPANY_PLACE = re.compile(r"\s+[·•|–—-]\s+")
_SENTENCE = re.compile(r"[.!?](?:\s|$)")
# Query keys that only track the click, so one posting keeps one id across emails.
_TRACKING = frozenset(
    {"trk", "trackingid", "tracking_id", "refid", "fbclid", "gclid", "mc_cid", "mc_eid",
     "lipi", "midtoken", "midsig", "otptoken"}
)
_LANGUAGE_NAMES = {
    "fi": "fi", "finnish": "fi", "suomi": "fi",
    "sv": "sv", "swedish": "sv", "svenska": "sv",
    "en": "en", "english": "en", "englanti": "en",
}
_MONTHS = (
    "january february march april may june july august september october november december"
).split()


class _HtmlText(HTMLParser):
    """HTML to lines. A link's address gets its own line; a finished card ends a paragraph."""

    _HIDDEN = {"script", "style", "head", "title"}
    _LINE = {"p", "div", "tr", "td", "br", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol"}
    _PARAGRAPH = {"table", "li", "article", "hr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._hidden = 0
        self._links: list[str] = []

    def _break(self, newlines: int) -> None:
        """End the line, without turning two neighbouring block tags into an empty line."""
        have = 0
        for part in reversed(self.parts):
            ending = part[len(part.rstrip(" \n")) :]
            have += ending.count("\n")
            if part.strip(" \n"):
                break
        self.parts.append("\n" * max(0, newlines - have))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._HIDDEN:
            self._hidden += 1
        elif tag == "a":
            href = dict(attrs).get("href") or ""
            self._links.append(href.strip() if _URL.match(href.strip()) else "")
        elif tag == "hr":
            self._break(2)
        elif tag in self._LINE or tag in self._PARAGRAPH:
            self._break(1)

    def handle_endtag(self, tag: str) -> None:
        if tag in self._HIDDEN:
            self._hidden = max(0, self._hidden - 1)
        elif tag == "a" and self._links:
            href = self._links.pop()
            if href:
                self._break(1)
                self.parts.append(href)
                self._break(1)
        elif tag in self._PARAGRAPH:
            self._break(2)
        elif tag in self._LINE:
            self._break(1)

    def handle_data(self, data: str) -> None:
        # White space between tags is not text.
        if not self._hidden and data.strip():
            self.parts.append(re.sub(r"\s+", " ", data))


def html_to_text(html: str) -> str:
    reader = _HtmlText()
    reader.feed(html)
    reader.close()
    lines = [line.strip() for line in "".join(reader.parts).split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines))


def _clean(text: str) -> str:
    text = text.encode("utf-8", "replace").decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    return "".join(char if char.isprintable() or char == "\n" else " " for char in text)


def _part_text(message: EmailMessage, kind: str) -> str:
    part = message.get_body(preferencelist=(kind,))
    if part is None:
        return ""
    try:
        return part.get_content()
    except (LookupError, ValueError):
        payload = part.get_payload(decode=True) or b""
        return payload.decode("utf-8", "replace")


def clean_url(url: str) -> str:
    url = url.rstrip(".,;:!?")
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not (key.lower().startswith("utm_") or key.lower() in _TRACKING)
    ]
    return urlunsplit(parts._replace(query=urlencode(query)))


def parse_deadline(value: str) -> date | None:
    """ISO, Finnish day.month.year, or "15 December 2027". Anything else stays empty."""
    value = value.strip().rstrip(".")
    try:
        if found := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", value):
            return date(*(int(part) for part in found.groups()))
        if found := re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", value):
            day, month, year = (int(part) for part in found.groups())
            return date(year, month, day)
        if found := re.fullmatch(r"(\d{1,2}) ([A-Za-z]+) (\d{4})", value):
            month = _MONTHS.index(found.group(2).lower()) + 1
            return date(int(found.group(3)), month, int(found.group(1)))
    except ValueError:
        return None
    return None


def _label(line: str) -> tuple[str, str] | None:
    found = _LABELLED.match(line)
    if found is None:
        return None
    name = _LABEL_OF.get(found.group(1).strip().lower())
    return None if name is None else (name, found.group(2).strip())


def _posting(
    lines: list[str],
    fields: dict[str, str],
    url: str | None,
    description: list[str],
) -> AlertPosting:
    text = "\n".join(lines).strip()[:MAX_TEXT_CHARS]
    words = " ".join(description)
    stated = _LANGUAGE_NAMES.get(fields.get("language", "").strip().lower())
    guessed = guess_language(words)
    return AlertPosting(
        title=fields.get("title") or None,
        company=fields.get("company") or None,
        location=fields.get("location") or None,
        url=url,
        language=stated or (guessed.value if guessed else None),
        deadline=parse_deadline(fields.get("deadline", "")),
        text=text,
        description_chars=len(words),
    )


def _labelled_postings(lines: list[str]) -> ParsedMail:
    """Blocks that start at a "Title:" line and end at the next one, a rule line, or the footer."""
    blocks: list[list[str]] = []
    block: list[str] | None = None
    for line in lines:
        found = _label(line)
        if found and found[0] == "title":
            block = [line]
            blocks.append(block)
        elif _RULE_LINE.match(line) or _FOOTER.search(line):
            block = None
        elif block is not None:
            block.append(line)
    postings: list[AlertPosting] = []
    for block in blocks:
        fields: dict[str, str] = {}
        urls: list[str] = []
        description: list[str] = []
        for line in block:
            found = _label(line)
            urls.extend(clean_url(url) for url in _URL.findall(line))
            if found and found[0] != "url":
                fields.setdefault(*found)
            elif not found and line and not _URL.search(line):
                description.append(line)
        postings.append(_posting(block, fields, urls[0] if urls else None, description))
    return ParsedMail(tuple(postings[:MAX_POSTINGS]))


def _card_postings(lines: list[str]) -> ParsedMail:
    """One paragraph per posting: title, then "Company · Location", then text, with one link."""
    paragraphs: list[list[str]] = [[]]
    for line in lines:
        if not line or _RULE_LINE.match(line):
            paragraphs.append([])
        else:
            paragraphs[-1].append(line)
    postings: list[AlertPosting] = []
    unrecognized = 0
    for paragraph in paragraphs:
        urls = {clean_url(url) for line in paragraph for url in _URL.findall(line)}
        if not urls or any(_FOOTER.search(line) for line in paragraph):
            continue
        # A line that is only a link, or "View job: <link>", says nothing about the job.
        words = [line for line in paragraph if not _URL.search(line)]
        # A first line such as "Company: X" is not a title.
        if len(urls) != 1 or len(words) < 2 or _label(words[0]):
            unrecognized += 1
            continue
        fields = {"title": words[0]}
        parts = _COMPANY_PLACE.split(words[1], maxsplit=1)
        rest = words[2:]
        named = _label(words[1]) is None and not _SENTENCE.search(words[1] + " ")
        if named and len(parts[0]) <= MAX_COMPANY_CHARS:
            fields["company"] = parts[0]
            if len(parts) == 2:
                fields["location"] = parts[1]
        else:
            # A sentence or a labelled line, so the second line names no company.
            rest = words[1:]
        description: list[str] = []
        for line in rest:
            found = _label(line)
            if found and found[0] != "url":
                fields.setdefault(*found)
            elif not found:
                description.append(line)
        postings.append(_posting(paragraph, fields, urls.pop(), description))
    return ParsedMail(tuple(postings[:MAX_POSTINGS]), unrecognized)


def split_postings(text: str) -> ParsedMail:
    lines = [line.strip() for line in _clean(text).split("\n")]
    if any((found := _label(line)) and found[0] == "title" for line in lines):
        return _labelled_postings(lines)
    return _card_postings(lines)


def _digest(plain: str, html: str) -> ParsedMail | None:
    """The part that yields the most jobs with a company; plain text on a tie. None: not a digest."""
    found = [split_text_digest(_clean(plain)), split_html_digest(html)]
    best = max(found, key=lambda p: (sum(bool(j.company) for j in p.postings), len(p.postings)))
    return best if best.postings else None


class EmailAlertParser:
    def parse(self, mail: RawMail) -> ParsedMail:
        if len(mail.data) > MAX_MAIL_BYTES:
            raise MailError(f"the message is larger than {MAX_MAIL_BYTES} bytes")
        try:
            message = message_from_bytes(mail.data, policy=policy.default)
            plain = _part_text(message, "plain")
            digest = _digest(plain, _part_text(message, "html"))
            if digest is not None:
                return digest
            parsed = split_postings(plain) if plain else ParsedMail(())
            if parsed.postings:
                return parsed
            html = _part_text(message, "html")
            from_html = split_postings(html_to_text(html)) if html else ParsedMail(())
        # The email library raises many kinds of error on a broken message.
        except Exception as exc:
            raise MailError(f"the message could not be read ({type(exc).__name__})") from exc
        return from_html if from_html.postings else parsed
