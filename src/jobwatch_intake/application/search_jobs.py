"""Layer: application.
Role: Find saved postings by words, place, and language. It only reads.
Depends on: domain and the ports.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from jobwatch_intake.application.ports import JobRepository
from jobwatch_intake.domain.job_posting import JobPosting, Language


@dataclass(frozen=True)
class SearchResult:
    jobs: tuple[JobPosting, ...]
    total: int

    @property
    def truncated(self) -> bool:
        return self.total > len(self.jobs)


def _matches(job: JobPosting, words: list[str], location: str, language: Language | None) -> bool:
    if language is not None and job.language != language:
        return False
    if location and location not in (job.location or "").casefold():
        return False
    fields = [
        value.casefold() for value in (job.title, job.company, job.location or "", job.text)
    ]
    return all(any(word in value for value in fields) for word in words)


class SearchJobs:
    def __init__(self, jobs: JobRepository):
        self._jobs = jobs

    def execute(
        self,
        query: str = "",
        location: str | None = None,
        language: Language | None = None,
        limit: int = 10,
    ) -> SearchResult:
        """Every word of the query must appear. An empty query lists all postings."""
        words = query.casefold().split()
        place = (location or "").strip().casefold()
        found = [
            job for job in self._jobs.list_all() if _matches(job, words, place, language)
        ]
        # Newest first, postings without a date last, then by id so the order is stable.
        found.sort(key=lambda job: job.id)
        found.sort(key=lambda job: job.published_at or date.min, reverse=True)
        return SearchResult(jobs=tuple(found[:limit]), total=len(found))
