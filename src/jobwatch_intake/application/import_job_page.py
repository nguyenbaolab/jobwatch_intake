"""Layer: application.
Role: Turn one saved HTML job page into a posting of the common schema.
Depends on: the standard library, domain, and application.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional, Protocol

from jobwatch_intake.application.save_job import SaveJob, SaveJobCommand, SaveJobResult
from jobwatch_intake.domain.job_posting import InvalidJobPosting

SOURCE = "html"


@dataclass(frozen=True)
class JobPage:
    """One posting as the page states it. None means the page does not say."""

    title: Optional[str]
    company: Optional[str]
    location: Optional[str]
    url: Optional[str]
    language: Optional[str]
    published_at: Optional[date]
    deadline: Optional[date]
    text: str


class JobPageParser(Protocol):
    def parse(self, html: str) -> JobPage:
        """Read the page as text. No link is opened."""


class ImportJobPage:
    def __init__(self, parser: JobPageParser, save_job: SaveJob):
        self._parser = parser
        self._save_job = save_job

    def execute(self, html: str, *, url: str | None = None, force: bool = False) -> SaveJobResult:
        """Save the posting. Raise InvalidJobPosting naming what the page does not give."""
        page = self._parser.parse(html)
        missing = [
            (name, "the page does not say")
            for name, value in (
                ("title", page.title),
                ("company", page.company),
                ("language", page.language),
            )
            if not value
        ]
        if missing:
            raise InvalidJobPosting(missing)
        return self._save_job.execute(
            SaveJobCommand(
                source=SOURCE,
                url=url or page.url,
                language=page.language,
                title=page.title,
                company=page.company,
                location=page.location,
                published_at=page.published_at,
                deadline=page.deadline,
                text=page.text,
                force=force,
            )
        )
