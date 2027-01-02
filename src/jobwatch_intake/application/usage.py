"""Layer: application.
Role: Record what each model call used, refuse calls over the monthly budget, and report both.
Depends on: the standard library, application.llm, application.ports, and domain.usage.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import ContextManager, Iterator, Protocol, Sequence

from jobwatch_intake.application.llm import LlmClient, LlmCompletion, LlmError, LlmMessage
from jobwatch_intake.application.ports import Clock
from jobwatch_intake.domain.usage import (
    Prices,
    UsageEntry,
    UsageRow,
    estimate_tokens,
    month_of,
    monthly_rows,
    percentile,
    spent,
)


class BudgetExceeded(LlmError):
    """The model is not called: the user's budget for this month is used up, or cannot be checked."""


class UsageLedger(Protocol):
    def append(self, entry: UsageEntry) -> None:
        """Keep one entry. Entries carry numbers and names, never text."""

    def entries(self) -> Sequence[UsageEntry]:
        """Every readable entry. Raise OSError when the ledger exists and cannot be read."""

    def check_writable(self) -> None:
        """Raise OSError when a new entry could not be kept."""

    def exclusive(self, user_id: str) -> ContextManager[None]:
        """Let one holder at a time, also in another process, spend for this user.

        Raise OSError when the ledger cannot be locked, and LlmUnavailable when another
        holder does not let go in time.
        """


class TurnTimes(Protocol):
    def turn_seconds(self, month: str) -> Sequence[float]:
        """How long each chat turn of that month took."""


class CostMeter:
    """The usage of one user. budget_usd is for one UTC calendar month; None means no limit.

    The limit is checked before a call and the cost is known after it, so the last call of a month
    may end over the limit. With a limit set, calls of one user run one at a time, so calls at the
    same time do not add to that.
    """

    def __init__(
        self,
        ledger: UsageLedger,
        user_id: str,
        clock: Clock,
        budget_usd: float | None = None,
    ):
        self._ledger = ledger
        self.user_id = user_id
        self._clock = clock
        self.budget_usd = budget_usd

    def check(self, prices: Prices | None) -> None:
        if self.budget_usd is None:
            return
        if prices is None:
            raise BudgetExceeded("a monthly budget is set, but the price of this model is not")
        try:
            used = spent(self._ledger.entries(), self.user_id, month_of(self._clock.now()))
        except OSError as exc:
            raise BudgetExceeded("the usage ledger cannot be read, so no model is called") from exc
        if used >= self.budget_usd:
            raise BudgetExceeded(
                f"the monthly budget of {self.budget_usd:g} USD is used up ({used:.4f} USD)"
            )

    @contextmanager
    def guard(self, prices: Prices | None) -> Iterator[None]:
        """Hold this around one model call and its record."""
        if self.budget_usd is None:
            yield
            return
        lock = self._ledger.exclusive(self.user_id)
        try:
            lock.__enter__()
        except OSError as exc:
            raise BudgetExceeded("the usage ledger cannot be locked, so no model is called") from exc
        try:
            self.check(prices)
            yield
        finally:
            lock.__exit__(None, None, None)

    def record(
        self,
        step: str,
        model: str,
        prices: Prices | None,
        prompt_tokens: int | None,
        completion_tokens: int | None,
        prompt_chars: int,
        completion_chars: int,
    ) -> None:
        estimated = prompt_tokens is None or completion_tokens is None
        if prompt_tokens is None:
            prompt_tokens = estimate_tokens(prompt_chars)
        if completion_tokens is None:
            completion_tokens = estimate_tokens(completion_chars)
        self._ledger.append(
            UsageEntry(
                at=self._clock.now(),
                user_id=self.user_id,
                step=step,
                model=model,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                cost_usd=None if prices is None else prices.cost(prompt_tokens, completion_tokens),
                estimated=estimated,
            )
        )

    def record_cache_hit(self, step: str, model: str) -> None:
        self._ledger.append(
            UsageEntry(self._clock.now(), self.user_id, step, model, 0, 0, 0.0, cached=True)
        )


class MeteredLlm:
    """An LlmClient that checks the budget before a call and records it after."""

    def __init__(
        self, llm: LlmClient, meter: CostMeter, step: str, model: str, prices: Prices | None
    ):
        self._llm = llm
        self._meter = meter
        self._step = step
        self._model = model
        self._prices = prices

    def complete(self, messages: Sequence[LlmMessage]) -> LlmCompletion:
        with self._meter.guard(self._prices):
            completion = self._llm.complete(messages)
            # The configured name, not the server's: a server must not choose what is written here.
            self._meter.record(
                self._step,
                self._model,
                self._prices,
                completion.prompt_tokens,
                completion.completion_tokens,
                sum(len(item.content) for item in messages),
                len(completion.text),
            )
        return completion


@dataclass(frozen=True)
class CostReport:
    rows: tuple[UsageRow, ...]
    month: str
    user_id: str
    budget_usd: float | None
    spent_usd: float
    turns: int
    p95_seconds: float | None


class ReportCosts:
    def __init__(self, meter: CostMeter, ledger: UsageLedger, turns: TurnTimes, clock: Clock):
        self._meter = meter
        self._ledger = ledger
        self._turns = turns
        self._clock = clock

    def execute(self, all_users: bool = False) -> CostReport:
        """all_users is for the person who runs the machine. A screen shows one user only."""
        month = month_of(self._clock.now())
        entries = list(self._ledger.entries())
        if not all_users:
            entries = [item for item in entries if item.user_id == self._meter.user_id]
        seconds = list(self._turns.turn_seconds(month))
        return CostReport(
            rows=monthly_rows(entries),
            month=month,
            user_id=self._meter.user_id,
            budget_usd=self._meter.budget_usd,
            spent_usd=spent(entries, self._meter.user_id, month),
            turns=len(seconds),
            p95_seconds=percentile(seconds, 0.95),
        )
