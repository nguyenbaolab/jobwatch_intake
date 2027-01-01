"""Layer: adapters.outbound.
Role: Ask the model for one SQL statement, and a replayed writer for tests and evals.
Depends on: the standard library, application, and domain.
"""

from __future__ import annotations

import re
from typing import Sequence

from jobwatch_intake.application.llm import LlmClient, LlmMessage
from jobwatch_intake.domain.sql_guard import VIEWS

_SCHEMA = "\n".join(f"{name}({', '.join(columns)})" for name, columns in VIEWS.items())
SYSTEM = f"""You write one PostgreSQL SELECT statement that answers a question about saved job
postings and applications. Reply with the SQL only: no explanation, no comment, no code fence.

Views you can read, and nothing else:
{_SCHEMA}

language is 'fi', 'en', or 'sv'. status is draft, submitted, interview, rejected, or offer.
Use JOIN ... ON, never a comma between tables. Do not write, change, or delete anything."""
RETRY = "That statement was rejected: {reason}. Reply with a corrected statement only."
_FENCE = re.compile(r"^```(?:sql)?\s*|\s*```$", re.IGNORECASE)


class LlmSqlWriter:
    def __init__(self, llm: LlmClient):
        self._llm = llm

    def write(self, question: str, failures: tuple[tuple[str, str], ...]) -> str:
        messages = [LlmMessage("system", SYSTEM), LlmMessage("user", question)]
        for sql, reason in failures:
            messages.append(LlmMessage("assistant", sql))
            # The reason can hold database text; it is cut so it stays a short hint.
            messages.append(LlmMessage("user", RETRY.format(reason=reason[:300])))
        text = self._llm.complete(messages).text.strip()
        return _FENCE.sub("", text).strip()


class ReplaySqlWriter:
    """Hand-written replies in order; the last one repeats. No language model."""

    def __init__(self, replies: Sequence[str]):
        self._replies = list(replies)

    def write(self, question: str, failures: tuple[tuple[str, str], ...]) -> str:
        return self._replies[min(len(failures), len(self._replies) - 1)]
