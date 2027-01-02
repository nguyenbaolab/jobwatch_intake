"""Layer: application.
Role: Turn the letter a person edited into a one-page document. Nothing is sent anywhere.
Depends on: the standard library, application.ports, and application.tailor.

The text is exactly what the person submitted; it is not checked or rewritten, because it is theirs.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Callable, Protocol

from jobwatch_intake.application.ports import Clock
from jobwatch_intake.application.tailor import TailoredView

MAX_BODY_CHARS = 6_000
MAX_CONTACT_CHARS = 200
SIGN_OFF = "Sincerely,"
_MONTHS = (
    "January February March April May June July August September October November December".split()
)


class ExportRefused(Exception):
    """No document can be made from this. The message says why."""


@dataclass(frozen=True)
class LetterDocument:
    name: str
    contact: str
    date: str
    company: str
    position: str
    # Greeting, paragraphs, and closing, as the person left them.
    body: str
    sign_off: str = SIGN_OFF


class LetterRenderer(Protocol):
    def render(self, document: LetterDocument) -> bytes:
        """A one-page A4 PDF. Raise ExportRefused when it cannot be one."""


def written_date(day: date) -> str:
    return f"{day.day} {_MONTHS[day.month - 1]} {day.year}"


class ExportLetter:
    def __init__(
        self, load: Callable[[str], TailoredView], renderer: LetterRenderer, clock: Clock
    ):
        self._load = load
        self._renderer = renderer
        self._clock = clock

    def execute(self, application_id: str, body: str, contact: str) -> bytes:
        view = self._load(application_id)
        if view.outdated:
            raise ExportRefused(
                f"{' and '.join(view.outdated)} changed since this review; prepare the review again"
            )
        body = body.replace("\r\n", "\n").replace("\r", "\n").strip()
        contact = " ".join(contact.split())
        if not body:
            raise ExportRefused("the letter is empty")
        if len(body) > MAX_BODY_CHARS or len(contact) > MAX_CONTACT_CHARS:
            raise ExportRefused("the letter or the contact line is too long for one page")
        return self._renderer.render(
            LetterDocument(
                name=view.profile.display_name,
                contact=contact,
                date=written_date(self._clock.now().astimezone().date()),
                company=" ".join(view.job.company.split()),
                position=" ".join(view.job.title.split()),
                body=body,
            )
        )
