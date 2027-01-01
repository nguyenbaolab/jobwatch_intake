"""Layer: adapters.outbound.
Role: Check that row level security will hold a connection back, and run statements as one user.
Depends on: the standard library. The connection is a pg8000 native connection.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator


class UnsafeDatabaseRole(Exception):
    """The connection would not be held back by row level security."""


def require_rls(connection: Any, table: str) -> None:
    row = connection.run(
        # A member of a role can SET ROLE to it, so every role this one belongs to counts.
        # The table owner can switch row level security off, so it may not be the app role.
        "SELECT EXISTS (SELECT 1 FROM pg_roles r"
        "     WHERE pg_has_role(current_user, r.oid, 'MEMBER')"
        "     AND (r.rolsuper OR r.rolbypassrls)),"
        " c.relrowsecurity, c.relforcerowsecurity,"
        " pg_has_role(current_user, c.relowner, 'MEMBER')"
        " FROM pg_class c WHERE c.oid = to_regclass(:table)",
        table=table,
    )
    bypasses, enabled, forced, owns = row[0] if row else (True, False, False, True)
    if bypasses or not enabled or not forced or owns:
        raise UnsafeDatabaseRole(
            f"{table} needs forced row level security, and a role that neither owns the "
            "table nor can become a role that bypasses the policy"
        )


def own_rows_policy(table: str) -> tuple[str, ...]:
    return (
        f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
        f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY",
        f"DROP POLICY IF EXISTS own_rows ON {table}",
        f"""CREATE POLICY own_rows ON {table}
        USING (user_id = current_setting('app.user_id', true))
        WITH CHECK (user_id = current_setting('app.user_id', true))""",
    )


@contextmanager
def as_user(connection: Any, user_id: str) -> Iterator[Any]:
    connection.run("BEGIN")
    try:
        # true: the setting ends with this transaction, so it cannot leak to the next call.
        connection.run("SELECT set_config('app.user_id', :user_id, true)", user_id=user_id)
        yield connection
    except BaseException:
        connection.run("ROLLBACK")
        raise
    connection.run("COMMIT")
