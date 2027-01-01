"""Layer: application.
Role: The text-to-SQL agent: ask a writer for SQL, check it, run it read-only, and let the writer
try again with the error. The answer is the rows; no model writes a sentence about them.
Depends on: the standard library, domain, and application.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from jobwatch_intake.domain.sql_guard import UnsafeSql, check_sql

MAX_ATTEMPTS = 3
MAX_ROWS = 50


class QueryFailed(Exception):
    """The database refused or could not finish the statement."""


@dataclass(frozen=True)
class Rows:
    columns: tuple[str, ...]
    rows: tuple[tuple, ...]
    truncated: bool = False


class SqlWriter(Protocol):
    def write(self, question: str, failures: tuple[tuple[str, str], ...]) -> str:
        """One SQL statement. failures holds the (sql, reason) of every earlier try."""


class ReadOnlyDatabase(Protocol):
    def query(self, sql: str, limit: int) -> Rows:
        """Run one read. Raise QueryFailed."""


@dataclass(frozen=True)
class Answer:
    sql: str | None
    rows: Rows | None
    # (sql, reason) of the tries that did not work, oldest first.
    failures: tuple[tuple[str, str], ...]


class AskDatabase:
    def __init__(self, writer: SqlWriter, database: ReadOnlyDatabase):
        self._writer = writer
        self._database = database

    def execute(self, question: str) -> Answer:
        failures: tuple[tuple[str, str], ...] = ()
        if not question.strip():
            return Answer(None, None, failures)
        for _ in range(MAX_ATTEMPTS):
            sql = self._writer.write(question, failures)
            try:
                checked = check_sql(sql)
                return Answer(checked, self._database.query(checked, MAX_ROWS), failures)
            except (UnsafeSql, QueryFailed) as exc:
                failures += ((sql, str(exc)),)
        return Answer(None, None, failures)
