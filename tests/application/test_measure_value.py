"""Layer: test.
Role: Minutes per application, applications per week, and interview rate, on made-up records.
"""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from jobwatch_intake.application.audit import AuditEntry
from jobwatch_intake.application.measure_value import MeasureValue

MONDAY = datetime(2027, 1, 4, 9, 0, tzinfo=timezone.utc)


def measure(entries=(), shown=None, statuses=None, now=MONDAY):
    reviews = [SimpleNamespace(application_id=key, shown_at=at) for key, at in (shown or {}).items()]
    applications = [
        SimpleNamespace(id=key, status=SimpleNamespace(value=value))
        for key, value in (statuses or {}).items()
    ]
    return MeasureValue(
        SimpleNamespace(list_all=lambda: applications),
        SimpleNamespace(list_all=lambda: reviews),
        SimpleNamespace(list_all=lambda: tuple(entries)),
        SimpleNamespace(now=lambda: now),
    ).execute()


def moved(application_id: str, to: str, at: datetime) -> AuditEntry:
    return AuditEntry("local-user", at, application_id, "", to)


def test_nothing_stored_gives_blanks_and_not_zeros():
    report = measure()
    assert report.submitted == 0 and report.weeks == 0
    assert report.minutes_median is None and report.per_week is None
    assert report.interview_rate is None


def test_the_three_numbers():
    week_two = MONDAY + timedelta(days=7)
    entries = [
        moved("a", "submitted", MONDAY + timedelta(minutes=10)),
        moved("b", "submitted", MONDAY + timedelta(minutes=20)),
        moved("c", "submitted", week_two + timedelta(days=3)),
        moved("a", "interview", week_two),
    ]
    report = measure(
        entries,
        # c was left open for days, so its time is not counted.
        shown={"a": MONDAY, "b": MONDAY, "c": MONDAY},
        statuses={"a": "interview", "b": "rejected", "c": "submitted"},
        now=MONDAY + timedelta(days=15),
    )
    assert (report.minutes_median, report.minutes_counted, report.minutes_left_out) == (15, 2, 1)
    assert (report.weeks, report.per_week) == (3, 1.0)
    assert (report.interviews, report.waiting, report.interview_rate) == (1, 1, 1 / 3)
