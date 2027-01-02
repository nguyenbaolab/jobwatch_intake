"""Layer: application.
Role: One run of the mail fetch, with the counters the person sees. Each message is counted once,
however often the schedule reads it again.
Depends on: the standard library, domain, and application.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, replace
from datetime import datetime
from typing import ContextManager, Optional, Protocol

from jobwatch_intake.application.ingest_alerts import (
    IngestAlerts,
    MailError,
    MailOutcome,
    MailSource,
    RawMail,
)
from jobwatch_intake.application.ports import Clock, JobRepository
from jobwatch_intake.domain.job_posting import JobPosting


class MailBusy(MailError):
    """Another fetch is running on the same data directory."""


@dataclass(frozen=True)
class MailCounts:
    mails_read: int = 0
    # Postings saved with their description.
    saved: int = 0
    # Postings saved as a summary: no description yet.
    summary: int = 0
    # Postings not saved, waiting as drafts.
    incomplete: int = 0
    # Postings already known, from an earlier message or saved another way.
    duplicates: int = 0

    def plus(self, outcome: MailOutcome) -> MailCounts:
        statuses = [item.status for item in outcome.postings]
        return MailCounts(
            self.mails_read + 1,
            self.saved + statuses.count("saved"),
            self.summary + statuses.count("summary"),
            self.incomplete + statuses.count("incomplete"),
            self.duplicates
            + sum(s in ("already_saved", "look_alike", "incomplete_kept") for s in statuses),
        )


@dataclass(frozen=True)
class LastRun:
    at: datetime
    # Only what this run counted for the first time.
    counts: MailCounts
    # Empty when the run finished.
    error: str = ""


@dataclass(frozen=True)
class MailStats:
    totals: MailCounts = MailCounts()
    # Hashes of the messages already counted.
    seen: frozenset[str] = frozenset()
    last_run: Optional[LastRun] = None


class MailStatsStore(Protocol):
    def load(self) -> MailStats:
        """Empty when nothing was counted yet. Raise MailError when damaged."""

    def save(self, stats: MailStats) -> None:
        """Replace the stored counters. Raise MailError."""

    def lock(self) -> ContextManager[None]:
        """Held for one run. Raise MailBusy at once when another run holds it."""


def message_key(mail: RawMail) -> str:
    return hashlib.sha256(mail.key.encode("utf-8") if mail.key else mail.data).hexdigest()


class FetchJobMail:
    def __init__(self, ingest: IngestAlerts, store: MailStatsStore, clock: Clock):
        self._ingest = ingest
        self._store = store
        self._clock = clock

    def execute(
        self, source: MailSource, *, dry_run: bool = False, keep_look_alikes: bool = False
    ) -> tuple[tuple[MailOutcome, ...], MailCounts]:
        """The outcome of each message, and what was counted for the first time.

        A dry run counts nothing. Raise MailError; the failed run is recorded.
        """
        if dry_run:
            return self._ingest.execute(
                source, dry_run=True, keep_look_alikes=keep_look_alikes
            ), MailCounts()
        with self._store.lock():
            stats = self._store.load()
            run = MailCounts()

            def count(mail: RawMail, outcome: MailOutcome) -> None:
                nonlocal stats, run
                key = message_key(mail)
                if key in stats.seen:
                    return
                run = run.plus(outcome)
                # Written after each message, so an interrupted run loses no count.
                stats = replace(stats, totals=stats.totals.plus(outcome), seen=stats.seen | {key})
                self._store.save(stats)

            try:
                results = self._ingest.execute(
                    source, keep_look_alikes=keep_look_alikes, on_message=count
                )
            except MailError as exc:
                self._store.save(replace(stats, last_run=LastRun(self._clock.now(), run, str(exc))))
                raise
            self._store.save(replace(stats, last_run=LastRun(self._clock.now(), run)))
            return results, run


@dataclass(frozen=True)
class MailReport:
    totals: MailCounts
    last_run: Optional[LastRun]
    # Saved summary postings that still wait for a description.
    waiting_description: tuple[JobPosting, ...]


class ReportMail:
    def __init__(self, store: MailStatsStore, jobs: JobRepository):
        self._store = store
        self._jobs = jobs

    def execute(self) -> MailReport:
        stats = self._store.load()
        waiting = tuple(job for job in self._jobs.list_all() if job.summary_only)
        return MailReport(stats.totals, stats.last_run, waiting)
