"""Layer: application.
Role: The monthly money cap of the paid API. A call is refused when its worst case would pass the cap.
Depends on: the standard library, application.usage, application.llm, and domain.usage.

The cap is checked against the most a call can cost, not what earlier calls cost, so the recorded
spend of a month does not pass the cap. A call with no answer may still have been billed, so its
worst case is recorded.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from jobwatch_intake.application.ports import Clock
from jobwatch_intake.application.usage import BudgetExceeded, CostMeter, UsageLedger
from jobwatch_intake.domain.usage import Prices, UsageEntry, month_of

API_STEP = "api_tailoring"


class ApiBudget:
    def __init__(
        self,
        ledger: UsageLedger,
        meter: CostMeter,
        clock: Clock,
        cap_usd: float,
        prices: Prices,
    ):
        self._ledger = ledger
        # The budget for all models, when one is set, applies to the API too.
        self._meter = meter
        self._clock = clock
        self.cap_usd = cap_usd
        self.prices = prices

    def spent_usd(self) -> float:
        """API spend of this user in this UTC month. Raise OSError when it cannot be read."""
        month = month_of(self._clock.now())
        return sum(
            entry.cost_usd or 0.0
            for entry in self._ledger.entries()
            if entry.user_id == self._meter.user_id
            and entry.step == API_STEP
            and month_of(entry.at) == month
        )

    @contextmanager
    def reserve(self, max_prompt_tokens: int, max_output_tokens: int) -> Iterator[None]:
        """Hold this around one call and its record. Raise BudgetExceeded before a call over the cap."""
        worst = self.prices.cost(max_prompt_tokens, max_output_tokens)
        lock = self._ledger.exclusive(self._meter.user_id)
        try:
            lock.__enter__()
        except OSError as exc:
            raise BudgetExceeded("the usage ledger cannot be locked, so the API is not called") from exc
        try:
            try:
                # A spend that cannot be written down would not count against the cap.
                self._ledger.check_writable()
                used = self.spent_usd()
            except OSError as exc:
                raise BudgetExceeded("the usage ledger cannot be used, so the API is not called") from exc
            if used + worst > self.cap_usd:
                raise BudgetExceeded(
                    f"the monthly API cap of {self.cap_usd:g} USD would be passed "
                    f"({used:.4f} USD used, this call could cost {worst:.4f} USD)"
                )
            self._meter.check(self.prices)
            yield
        finally:
            lock.__exit__(None, None, None)

    def record(
        self, model: str, prompt_tokens: int, output_tokens: int, estimated: bool = False
    ) -> None:
        self._ledger.append(
            UsageEntry(
                at=self._clock.now(),
                user_id=self._meter.user_id,
                step=API_STEP,
                model=model,
                prompt_tokens=prompt_tokens,
                completion_tokens=output_tokens,
                cost_usd=self.prices.cost(prompt_tokens, output_tokens),
                estimated=estimated,
            )
        )
