"""Layer: test.
Role: The routing rule and the usage numbers.
"""

from datetime import datetime, timedelta, timezone

from jobwatch_intake.domain.job_posting import JobPosting, Language
from jobwatch_intake.domain.routing import (
    LARGE,
    SMALL,
    SMALL_EXTRACT_MAX_CHARS,
    extraction_tier,
    summary_tier,
)
from jobwatch_intake.domain.usage import (
    Prices,
    UsageEntry,
    month_of,
    monthly_rows,
    percentile,
    spent,
)

NOW = datetime(2027, 1, 15, tzinfo=timezone.utc)


def posting(language: Language = Language.en, chars: int = 200) -> JobPosting:
    return JobPosting(
        id="job-0123456789ab",
        source="test",
        url=None,
        language=language,
        title="Data Engineer",
        company="Fake Oy",
        location=None,
        published_at=None,
        deadline=None,
        text="x" * chars,
        captured_at=NOW,
    )


def test_only_a_short_english_posting_is_extracted_by_the_small_model():
    assert extraction_tier(posting()) == SMALL
    assert extraction_tier(posting(chars=SMALL_EXTRACT_MAX_CHARS)) == SMALL
    assert extraction_tier(posting(chars=SMALL_EXTRACT_MAX_CHARS + 1)) == LARGE
    assert extraction_tier(posting(Language.fi)) == LARGE
    assert extraction_tier(posting(Language.sv)) == LARGE
    assert summary_tier(posting(Language.fi, 9000)) == SMALL


def entry(user="user-a", at=NOW, cost=0.5, cached=False, model="m") -> UsageEntry:
    return UsageEntry(at, user, "summary", model, 10, 5, cost, cached=cached)


def test_spending_counts_one_user_and_one_utc_month():
    local_new_year = datetime(2027, 2, 1, 1, 0, tzinfo=timezone(timedelta(hours=2)))
    entries = [entry(), entry(user="user-b"), entry(at=local_new_year), entry(cost=None)]
    assert month_of(local_new_year) == "2027-01"
    assert spent(entries, "user-a", "2027-01") == 1.0
    assert spent(entries, "user-a", "2027-02") == 0.0


def test_rows_keep_users_months_and_models_apart():
    rows = monthly_rows(
        [
            entry(),
            entry(cost=None),
            entry(cached=True, cost=0.0),
            entry(user="user-b", model="n"),
            entry(at=datetime(2026, 12, 31, tzinfo=timezone.utc)),
        ]
    )
    assert [(row.month, row.user_id) for row in rows] == [
        ("2027-01", "user-a"),
        ("2027-01", "user-b"),
        ("2026-12", "user-a"),
    ]
    first = rows[0]
    assert (first.calls, first.cache_hits, first.unpriced_calls) == (2, 1, 1)
    assert (first.prompt_tokens, first.completion_tokens, first.cost_usd) == (20, 10, 0.5)


def test_p95_is_a_value_that_was_measured():
    assert percentile([], 0.95) is None
    assert percentile([3.0], 0.95) == 3.0
    assert percentile(list(range(1, 101)), 0.95) == 95
    assert percentile(list(range(20, 0, -1)), 0.95) == 19
    assert percentile(list(range(1, 22)), 0.95) == 20


def test_prices_are_per_million_tokens():
    assert Prices(1.0, 2.0).cost(1_000_000, 500_000) == 2.0
