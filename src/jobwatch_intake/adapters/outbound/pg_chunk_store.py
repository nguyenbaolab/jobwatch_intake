"""Layer: adapters.outbound.
Role: Keep chunks in PostgreSQL, where row level security keeps users apart.
Depends on: the standard library, application, and domain. The connection is a pg8000
native connection made by the caller.

Vectors are plain double precision arrays and are ranked here; pgvector is not used yet.
The search has no WHERE on user_id on purpose: the database policy decides what is visible.
This protects against a forgotten filter in the application. It does not protect against
someone who can run their own SQL as the application role, because that role sets app.user_id.
"""

from __future__ import annotations

import re
from contextlib import contextmanager
from typing import Any, Iterator, Sequence

from jobwatch_intake.application.retrieval import Hit, rank
from jobwatch_intake.domain.chunking import Chunk, DocumentKind, check_user_id

TABLE = "retrieval_chunks"

_SCHEMA = (
    f"""CREATE TABLE IF NOT EXISTS {TABLE} (
        user_id text NOT NULL CHECK (user_id <> ''),
        doc_id text NOT NULL,
        ordinal integer NOT NULL,
        kind text NOT NULL,
        body text NOT NULL,
        embedding double precision[] NOT NULL,
        PRIMARY KEY (user_id, doc_id, ordinal))""",
    f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY",
    f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY",
    f"DROP POLICY IF EXISTS own_rows ON {TABLE}",
    f"""CREATE POLICY own_rows ON {TABLE}
        USING (user_id = current_setting('app.user_id', true))
        WITH CHECK (user_id = current_setting('app.user_id', true))""",
)


class UnsafeDatabaseRole(Exception):
    """The connection would not be held back by row level security."""


def create_schema(owner: Any, app_role: str) -> None:
    """Run once by the table owner. The application role must already exist."""
    if re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", app_role) is None:
        raise ValueError("the role name must be a plain lower-case identifier")
    for statement in _SCHEMA:
        owner.run(statement)
    owner.run(f"GRANT SELECT, INSERT, DELETE ON {TABLE} TO {app_role}")


class PgChunkStore:
    def __init__(self, connection: Any):
        row = connection.run(
            "SELECT r.rolsuper OR r.rolbypassrls, c.relrowsecurity"
            " FROM pg_roles r, pg_class c"
            " WHERE r.rolname = current_user AND c.oid = to_regclass(:table)",
            table=TABLE,
        )
        if not row or row[0][0] or not row[0][1]:
            raise UnsafeDatabaseRole(
                f"{TABLE} needs row level security and a role that cannot bypass it"
            )
        self._connection = connection

    @contextmanager
    def _as_user(self, user_id: str) -> Iterator[Any]:
        check_user_id(user_id)
        self._connection.run("BEGIN")
        try:
            # true: the setting ends with this transaction, so it cannot leak to the next call.
            self._connection.run("SELECT set_config('app.user_id', :user_id, true)", user_id=user_id)
            yield self._connection
        except BaseException:
            self._connection.run("ROLLBACK")
            raise
        self._connection.run("COMMIT")

    def replace(
        self, user_id: str, doc_id: str, items: Sequence[tuple[Chunk, Sequence[float]]]
    ) -> None:
        with self._as_user(user_id) as db:
            db.run(f"DELETE FROM {TABLE} WHERE doc_id = :doc_id", doc_id=doc_id)
            for chunk, vector in items:
                db.run(
                    f"INSERT INTO {TABLE} (user_id, doc_id, ordinal, kind, body, embedding)"
                    " VALUES (:user_id, :doc_id, :ordinal, :kind, :body,"
                    " CAST(:embedding AS double precision[]))",
                    user_id=user_id,
                    doc_id=doc_id,
                    ordinal=chunk.ordinal,
                    kind=chunk.kind.value,
                    body=chunk.text,
                    embedding=[float(value) for value in vector],
                )

    def search(self, user_id: str, vector: Sequence[float], limit: int) -> list[Hit]:
        with self._as_user(user_id) as db:
            rows = db.run(f"SELECT doc_id, kind, ordinal, body, embedding FROM {TABLE}")
        stored = [
            (Chunk(doc_id, DocumentKind(kind), ordinal, body), embedding)
            for doc_id, kind, ordinal, body, embedding in rows
        ]
        return rank(vector, stored, limit)
