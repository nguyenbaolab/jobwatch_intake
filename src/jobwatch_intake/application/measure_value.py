"""Layer: application.
Role: Work out minutes per application, applications per week, and the interview rate from what the
app stored. A number with nothing behind it is None, never a guess.
Depends on: the standard library, application, and domain.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from statistics import median

from jobwatch_intake.application.audit import AuditLog
from jobwatch_intake.application.ports import ApplicationRepository, Clock, ReviewRepository

# A longer gap means the review was left open or picked up another day, not worked on.
MAX_SITTING_MINUTES = 120.0
_REACHED_INTERVIEW = ("interview", "offer")


@dataclass(frozen=True)
class ValueReport:
    submitted: int
    # Median minutes from the first view of the review to Mark as submitted.
    minutes_median: float | None
    minutes_counted: int
    minutes_left_out: int
    weeks: int
    per_week: float | None
    interviews: int
    # Submitted and still without an answer, so the interview rate can only rise from these.
    waiting: int
    interview_rate: float | None


def _utc(at: datetime) -> datetime:
    return at if at.tzinfo is None else at.astimezone(timezone.utc)


def _monday(at: datetime):
    day = _utc(at).date()
    return day - timedelta(days=day.weekday())


class MeasureValue:
    def __init__(
        self,
        applications: ApplicationRepository,
        reviews: ReviewRepository,
        audit: AuditLog,
        clock: Clock,
    ):
        self._applications = applications
        self._reviews = reviews
        self._audit = audit
        self._clock = clock

    def execute(self) -> ValueReport:
        submitted: dict[str, datetime] = {}
        interviewed: set[str] = set()
        for entry in self._audit.list_all():
            if entry.to_status == "submitted":
                submitted.setdefault(entry.application_id, entry.at)
            elif entry.to_status in _REACHED_INTERVIEW:
                interviewed.add(entry.application_id)
        statuses = {item.id: item.status.value for item in self._applications.list_all()}
        interviewed |= {key for key, status in statuses.items() if status in _REACHED_INTERVIEW}
        interviews = len(interviewed & submitted.keys())

        packets = {packet.application_id: packet for packet in self._reviews.list_all()}
        minutes, left_out = [], 0
        for application_id, at in submitted.items():
            packet = packets.get(application_id)
            if packet is None or packet.shown_at is None:
                left_out += 1
                continue
            spent = (at - packet.shown_at).total_seconds() / 60
            if 0 <= spent <= MAX_SITTING_MINUTES:
                minutes.append(spent)
            else:
                left_out += 1

        weeks = 0
        if submitted:
            first = _monday(min(submitted.values()))
            weeks = max(1, (_monday(self._clock.now()) - first).days // 7 + 1)
        count = len(submitted)
        return ValueReport(
            submitted=count,
            minutes_median=median(minutes) if minutes else None,
            minutes_counted=len(minutes),
            minutes_left_out=left_out,
            weeks=weeks,
            per_week=count / weeks if weeks else None,
            interviews=interviews,
            waiting=sum(statuses.get(key) == "submitted" for key in submitted),
            interview_rate=interviews / count if count else None,
        )
