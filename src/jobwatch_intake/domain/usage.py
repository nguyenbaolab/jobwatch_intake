"""Layer: domain.
Role: One model use by one user, what it cost, and the numbers the cost screen shows.
Depends on: the standard library.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable, Sequence

# Used only when a server reports no token counts. A rough rule, not a tokenizer.
CHARS_PER_TOKEN = 4


@dataclass(frozen=True)
class Prices:
    """US dollars for one million tokens."""

    input: float
    output: float

    def cost(self, prompt_tokens: int, completion_tokens: int) -> float:
        return (prompt_tokens * self.input + completion_tokens * self.output) / 1_000_000


@dataclass(frozen=True)
class UsageEntry:
    at: datetime
    user_id: str
    step: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    # None: the price of this model is not set.
    cost_usd: float | None
    cached: bool = False
    # The token counts were worked out from the text length.
    estimated: bool = False


@dataclass(frozen=True)
class UsageRow:
    user_id: str
    month: str
    model: str
    calls: int
    cache_hits: int
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    unpriced_calls: int
    estimated_calls: int


def estimate_tokens(chars: int) -> int:
    return math.ceil(chars / CHARS_PER_TOKEN)


def month_of(at: datetime) -> str:
    """The UTC calendar month, as YYYY-MM."""
    if at.tzinfo is not None:
        at = at.astimezone(timezone.utc)
    return f"{at.year:04d}-{at.month:02d}"


def spent(entries: Iterable[UsageEntry], user_id: str, month: str) -> float:
    return sum(
        entry.cost_usd or 0.0
        for entry in entries
        if entry.user_id == user_id and month_of(entry.at) == month
    )


def monthly_rows(entries: Iterable[UsageEntry]) -> tuple[UsageRow, ...]:
    """One row for each user, month, and model. The newest month comes first."""
    groups: dict[tuple[str, str, str], list[UsageEntry]] = {}
    for entry in entries:
        groups.setdefault((entry.user_id, month_of(entry.at), entry.model), []).append(entry)
    rows = []
    for (user_id, month, model), items in groups.items():
        called = [item for item in items if not item.cached]
        rows.append(
            UsageRow(
                user_id=user_id,
                month=month,
                model=model,
                calls=len(called),
                cache_hits=len(items) - len(called),
                prompt_tokens=sum(item.prompt_tokens for item in called),
                completion_tokens=sum(item.completion_tokens for item in called),
                cost_usd=sum(item.cost_usd or 0.0 for item in called),
                unpriced_calls=sum(item.cost_usd is None for item in called),
                estimated_calls=sum(item.estimated for item in called),
            )
        )
    rows.sort(key=lambda row: (row.user_id, row.model))
    rows.sort(key=lambda row: row.month, reverse=True)
    return tuple(rows)


def percentile(values: Sequence[float], share: float) -> float | None:
    """Nearest rank: the smallest value with at least this share of the values at or below it."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(share * len(ordered) - 1e-9))
    return ordered[min(rank, len(ordered)) - 1]
