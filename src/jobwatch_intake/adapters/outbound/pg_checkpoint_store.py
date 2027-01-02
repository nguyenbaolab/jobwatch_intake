"""Layer: adapters.outbound.
Role: Keep each chat thread's state in PostgreSQL, where row level security keeps users apart.
Each call opens its own connection, so a restarted server or database needs nothing more.
Depends on: the standard library, application, domain, and pg_rls. The connections are pg8000
native connections made by the caller.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Sequence

from jobwatch_intake.adapters.outbound.pg_rls import (
    UnsafeDatabaseRole,
    as_user,
    own_rows_policy,
    require_rls,
)
from jobwatch_intake.application.chat_checkpoint import CheckpointError
from jobwatch_intake.application.user_data import DataGroup, UserDataError
from jobwatch_intake.domain.chunking import check_user_id

TABLE = "chat_checkpoints"

_SCHEMA = (
    # The state is text, not jsonb: jsonb refuses the NUL character a tool result may hold.
    f"""CREATE TABLE IF NOT EXISTS {TABLE} (
        user_id text NOT NULL CHECK (user_id <> ''),
        thread_id text NOT NULL,
        state text NOT NULL,
        updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (user_id, thread_id))""",
    *own_rows_policy(TABLE),
)


def create_checkpoint_schema(owner: Any, app_role: str) -> None:
    """Run once by the table owner. The application role must already exist."""
    if re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", app_role) is None:
        raise ValueError("the role name must be a plain lower-case identifier")
    for statement in _SCHEMA:
        owner.run(statement)
    owner.run(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {TABLE} TO {app_role}")


class PgCheckpointStore:
    def __init__(self, connect: Callable[[], Any], user_id: str):
        self._connect = connect
        self._user_id = check_user_id(user_id)

    def _run(self, statement: str, **values: Any) -> list[Any]:
        try:
            connection = self._connect()
            try:
                require_rls(connection, TABLE)
                with as_user(connection, self._user_id) as db:
                    return db.run(statement, **values) or []
            finally:
                connection.close()
        except UnsafeDatabaseRole as exc:
            raise CheckpointError(str(exc)) from exc
        except Exception as exc:
            # The driver's message can quote the statement's values, so it is not passed on.
            raise CheckpointError(
                f"the checkpoint database did not answer ({type(exc).__name__})"
            ) from exc

    def check(self) -> None:
        """Fail at start, not at the first message."""
        self._run(f"SELECT 1 FROM {TABLE} LIMIT 1")

    def load(self, thread_id: str) -> dict[str, Any] | None:
        rows = self._run(
            f"SELECT state FROM {TABLE} WHERE user_id = :user_id AND thread_id = :thread_id",
            user_id=self._user_id,
            thread_id=thread_id,
        )
        if not rows:
            return None
        try:
            state = json.loads(rows[0][0])
        except (ValueError, RecursionError) as exc:
            raise CheckpointError("the stored conversation cannot be read") from exc
        if not isinstance(state, dict):
            raise CheckpointError("the stored conversation cannot be read")
        return state

    def save(self, thread_id: str, state: dict[str, Any]) -> None:
        self._run(
            f"INSERT INTO {TABLE} (user_id, thread_id, state) VALUES (:user_id, :thread_id, :state)"
            " ON CONFLICT (user_id, thread_id) DO UPDATE SET state = :state, updated_at = now()",
            user_id=self._user_id,
            thread_id=thread_id,
            state=json.dumps(state, ensure_ascii=True),
        )

    def delete(self, thread_id: str) -> None:
        self._run(
            f"DELETE FROM {TABLE} WHERE user_id = :user_id AND thread_id = :thread_id",
            user_id=self._user_id,
            thread_id=thread_id,
        )

    def describe(self) -> Sequence[DataGroup]:
        count = len(self._own_rows())
        return (DataGroup("your stored chat threads", count),) if count else ()

    def export(self) -> Sequence[tuple[str, bytes]]:
        return tuple(
            (f"chat/{thread_id}.json", state.encode("utf-8"))
            for thread_id, state in self._own_rows()
        )

    def delete_all(self) -> int:
        try:
            return len(
                self._run(
                    f"DELETE FROM {TABLE} WHERE user_id = :user_id RETURNING thread_id",
                    user_id=self._user_id,
                )
            )
        except CheckpointError as exc:
            raise UserDataError(str(exc)) from exc

    def left(self) -> Sequence[str]:
        return ()

    def _own_rows(self) -> list[Any]:
        try:
            return self._run(
                f"SELECT thread_id, state FROM {TABLE} WHERE user_id = :user_id ORDER BY thread_id",
                user_id=self._user_id,
            )
        except CheckpointError as exc:
            raise UserDataError(str(exc)) from exc


class OwnChatThreads:
    """The stored chat of one user, as a place that holds user data."""

    def __init__(self, store: PgCheckpointStore):
        self.describe = store.describe
        self.export = store.export
        self.delete = store.delete_all
        self.left = store.left
