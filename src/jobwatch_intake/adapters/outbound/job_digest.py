"""Layer: adapters.outbound.
Role: Split a LinkedIn, ITviec, or TopCV alert digest into summary postings.
Depends on: the standard library, application, and domain.

A digest lists many jobs and describes none of them, so every posting here is a summary: title,
company, and whatever of location, salary, and skills the mail shows. A job is recognized by the
address of its link, which is only compared as text and never opened.

The layouts come from made-up mails. They have not been checked against real alerts.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from urllib.parse import urlsplit, urlunsplit

from jobwatch_intake.application.ingest_alerts import AlertPosting, ParsedMail
from jobwatch_intake.domain.language_guess import guess_language
from jobwatch_intake.domain.skill_guard import SKILL_NAMES

MAX_POSTINGS = 50
# A card is a few short lines. More than this is the rest of the mail.
MAX_CARD_LINES = 20

_URL = re.compile(r"https?://[^\s<>\"'()\[\]]+")
_RULE = re.compile(r"^(?:[-=_~]{3,}|\*(?:\s*\*){2,})$")
_END = re.compile(
    r"unsubscribe|you are receiving this|manage (?:your )?(?:job )?alerts?|email preferences|"
    r"see all jobs|view all|xem tất cả|xem thêm|hủy đăng ký|huỷ đăng ký",
    re.IGNORECASE,
)
# Buttons and badges: they say nothing about the job.
_NOISE = re.compile(
    r"^(?:(?:view|see) (?:job|details)|apply(?: now)?|easy apply|save(?: job)?|xem (?:chi tiết|việc làm)|"
    r"ứng tuyển(?: ngay)?|(?:super )?hot|new|mới|actively (?:hiring|recruiting)|"
    r"this company is actively (?:hiring|recruiting)|apply with (?:resume|profile).*|"
    r"(?:posted|đăng) .*(?:ago|trước)|\d+ (?:connections?|alumni|school alum).*)[\s:.!>→-]*$",
    re.IGNORECASE,
)
_SALARY = re.compile(
    r"\$|\bUSD\b|\bVND\b|\btriệu\b|€|£|thoả thuận|thỏa thuận|\bnegotiable\b|love it|"
    r"view salary|xem (?:mức )?lương",
    re.IGNORECASE,
)
_PLACE = re.compile(
    r"\b(?:ho chi minh|hồ chí minh|hcm|ha ?noi|hà nội|da ?nang|đà nẵng|viet ?nam|việt nam|"
    r"remote|hybrid|on-?site|at office|tại văn phòng|helsinki|espoo|tampere|vantaa|oulu|finland)\b",
    re.IGNORECASE,
)
_LABELLED = re.compile(
    r"^(salary|lương|mức lương|skills?|kỹ năng|location|địa điểm|company|công ty)\s*:\s*(.+)$",
    re.IGNORECASE,
)
_LABEL_NAMES = {
    "salary": "salary", "lương": "salary", "mức lương": "salary",
    "skill": "skills", "skills": "skills", "kỹ năng": "skills",
    "location": "location", "địa điểm": "location",
    "company": "company", "công ty": "company",
}
_SPLIT_ITEMS = re.compile(r"\s*[,|;•·]\s*")
_SPLIT_COMPANY = re.compile(r"\s+[·•|–—-]\s+")


def job_link(url: str) -> str | None:
    """The stable address of one job on a known board, or None. Tracking parts are dropped."""
    try:
        parts = urlsplit(url.rstrip(".,;:!?"))
        host = (parts.hostname or "").lower()
    except ValueError:
        return None

    def on(domain: str) -> bool:
        return host == domain or host.endswith("." + domain)

    path = parts.path
    if on("linkedin.com"):
        found = re.fullmatch(r"/(?:comm/)?jobs/view/(?:[^/]*-)?(\d+)/?", path)
        return f"https://www.linkedin.com/jobs/view/{found[1]}" if found else None
    known = (on("itviec.com") and re.fullmatch(r"/(?:[a-z]{2}/)?it-jobs/[^/]+-\d{3,}/?", path)) or (
        on("topcv.vn")
        and re.fullmatch(r"/(?:viec-lam/[^/]+/\d+|brand/[^/]+/tuyen-dung/[^/]+-j\d+)\.html", path)
    )
    return urlunsplit(("https", host, path.rstrip("/"), "", "")) if known else None


def _skill_items(line: str) -> list[str]:
    """The items of a line that names only known skills, else nothing."""
    items = [item for item in _SPLIT_ITEMS.split(line) if item]
    known = all(any(p.fullmatch(item) for _, p in SKILL_NAMES) for item in items)
    return items if known else []


def _is_tag(line: str) -> bool:
    return len(line) <= 30 and len(line.split()) <= 3 and not re.search(r"[.!?:]|\d{2}", line)


def _card(title: str, lines: list[str], url: str) -> AlertPosting:
    tags_allowed = "itviec.com" in url
    found: dict[str, str] = {}
    skills: list[str] = []
    rest: list[str] = []
    for line in lines:
        if labelled := _LABELLED.match(line):
            name, value = _LABEL_NAMES[labelled[1].lower()], labelled[2].strip()
            if name == "skills":
                skills += [item for item in _SPLIT_ITEMS.split(value) if item]
            else:
                found.setdefault(name, value)
        elif len(line) <= 60 and _SALARY.search(line):
            found.setdefault("salary", line)
        elif items := _skill_items(line):
            skills += items
        elif "company" not in found and not _PLACE.fullmatch(line):
            parts = _SPLIT_COMPANY.split(line, maxsplit=1)
            found["company"] = parts[0]
            if len(parts) == 2:
                found.setdefault("location", parts[1])
        elif "location" not in found and len(line) <= 60 and (
            _PLACE.search(line) or ("linkedin.com" in url and _is_tag(line))
        ):
            found["location"] = line
        elif tags_allowed and _is_tag(line) and not _PLACE.search(line):
            skills.append(line)
        elif not _PLACE.search(line):
            rest.append(line)
    skills = list(dict.fromkeys(skills))
    text = [title, found.get("company", ""), found.get("location", "")]
    if "salary" in found:
        text.append(f"Salary: {found['salary']}")
    if skills:
        text.append(f"Skills: {', '.join(skills)}")
    text = "\n".join([line for line in [*text, *rest] if line])
    language = guess_language(text)
    return AlertPosting(
        title=title,
        company=found.get("company"),
        location=found.get("location"),
        url=url,
        language=language.value if language else None,
        deadline=None,
        text=text,
        # A digest never holds a description; a teaser line in it is not one.
        description_chars=0,
        salary=found.get("salary"),
        skills=tuple(skills),
    )


def _collect(cards: list[tuple[str, str, list[str]]], unrecognized: int) -> ParsedMail:
    postings: dict[str, AlertPosting] = {}
    for title, url, lines in cards:
        postings.setdefault(url, _card(title, lines[:MAX_CARD_LINES], url))
    return ParsedMail(tuple(postings.values())[:MAX_POSTINGS], unrecognized)


def split_text_digest(text: str) -> ParsedMail:
    """Plain text: the lines of a job come first, its link after them."""
    current: list[str] = []
    previous: list[str] = []
    cards: list[tuple[str, str, list[str]]] = []
    unrecognized = 0
    for line in (raw.strip() for raw in text.split("\n")):
        links = [link for url in _URL.findall(line) if (link := job_link(url))]
        if links:
            lines = current or previous
            if lines:
                cards.append((lines[0], links[0], lines[1:]))
            elif all(links[0] != url for _, url, _ in cards):
                unrecognized += 1
            current, previous = [], []
        elif _RULE.match(line) or _END.search(line):
            current, previous = [], []
        elif not line:
            if current:
                current, previous = [], current
        elif not _URL.search(line) and not _NOISE.match(line):
            current.append(line)
    return _collect(cards, unrecognized)


class _Cards(HTMLParser):
    """HTML: a job starts at the first link to it; the linked words are its title."""

    _HIDDEN = {"script", "style", "head", "title"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        # (job link, words inside that link, the other words), in the order of the mail.
        self.cards: list[tuple[str, list[str], list[str]]] = []
        self._hidden = 0
        self._inside: str | None = None
        self._open = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._HIDDEN:
            self._hidden += 1
        elif tag == "a":
            self._inside = job_link((dict(attrs).get("href") or "").strip())
            if self._inside:
                if not self.cards or self.cards[-1][0] != self._inside:
                    self.cards.append((self._inside, [], []))
                self._open = True

    def handle_endtag(self, tag: str) -> None:
        if tag in self._HIDDEN:
            self._hidden = max(0, self._hidden - 1)
        elif tag == "a":
            self._inside = None

    def handle_data(self, data: str) -> None:
        words = " ".join(data.split())
        if self._hidden or not words:
            return
        if _END.search(words):
            self._open = False
        elif self._open and not _NOISE.match(words) and not _URL.search(words):
            self.cards[-1][1 if self._inside else 2].append(words)


def split_html_digest(html: str) -> ParsedMail:
    reader = _Cards()
    reader.feed(html)
    reader.close()
    cards = [(linked[0], url, linked[1:] + others) for url, linked, others in reader.cards if linked]
    titled = {url for _, url, _ in cards}
    return _collect(cards, len({url for url, _, _ in reader.cards} - titled))
