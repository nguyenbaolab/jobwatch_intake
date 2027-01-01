"""Layer: adapters.outbound.
Role: Copy postings and applications into PostgreSQL, publish two views, and read them through a
role that can do nothing else.
Depends on: the standard library, application, and domain. Connections are pg8000 native
connections made by the caller.

Use a database that holds nothing else: setup takes rights away from PUBLIC in that database.
"""

from __future__ import annotations

import re
from typing import Any, Sequence

from jobwatch_intake.application.text_to_sql import QueryFailed, Rows
from jobwatch_intake.domain.application import Application
from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.sql_guard import VIEWS

DATA = "jobwatch_data"
API = "jobwatch_api"
TIMEOUT_MS = 3000
_MAX_CELL = 300
_TYPES = {"published_at": "date", "deadline": "date"} | {
    name: "timestamptz" for name in ("captured_at", "created_at", "updated_at")
}
_TABLES = {"jobs": "job_rows", "applications": "application_rows"}
# Any role may call these, and they write.
_LARGE_OBJECT_WRITERS = (
    "lo_creat(integer)",
    "lo_create(oid)",
    "lo_from_bytea(oid, bytea)",
    "lo_put(oid, bigint, bytea)",
    "lo_unlink(oid)",
    "lowrite(integer, bytea)",
)


class UnsafeDatabaseRole(Exception):
    """The role of this connection could write or read more than the views."""


def _identifier(name: str) -> str:
    if re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", name) is None:
        raise ValueError("the role name must be a plain lower-case identifier")
    return name


def create_sql_schema(admin: Any, reader_role: str) -> None:
    """Run by a superuser that owns the database. The reader role must already exist."""
    role = _identifier(reader_role)
    database = _identifier(admin.run("SELECT current_database()")[0][0])
    statements = [
        f"CREATE SCHEMA IF NOT EXISTS {DATA}",
        f"CREATE SCHEMA IF NOT EXISTS {API}",
        "REVOKE CREATE ON SCHEMA public FROM PUBLIC",
        f"REVOKE CREATE, TEMPORARY ON DATABASE {database} FROM PUBLIC",
        *(
            f"REVOKE EXECUTE ON FUNCTION pg_catalog.{signature} FROM PUBLIC"
            for signature in _LARGE_OBJECT_WRITERS
        ),
    ]
    for view, columns in VIEWS.items():
        table = f"{DATA}.{_TABLES[view]}"
        defined = ", ".join(f"{name} {_TYPES.get(name, 'text')}" for name in columns)
        statements.append(f"CREATE TABLE IF NOT EXISTS {table} ({defined})")
        statements.append(
            f"CREATE OR REPLACE VIEW {API}.{view} AS SELECT {', '.join(columns)} FROM {table}"
        )
        statements.append(f"GRANT SELECT ON {API}.{view} TO {role}")
    statements += [
        f"GRANT USAGE ON SCHEMA {API} TO {role}",
        f"ALTER ROLE {role} SET search_path = {API}",
        f"ALTER ROLE {role} SET default_transaction_read_only = on",
        f"ALTER ROLE {role} SET statement_timeout = {TIMEOUT_MS}",
    ]
    for statement in statements:
        admin.run(statement)


def _job_values(job: JobPosting) -> dict:
    return {
        "job_id": job.id,
        "title": job.title,
        "company": job.company,
        "location": job.location,
        "language": job.language.value,
        "source": job.source,
        "published_at": job.published_at,
        "deadline": job.deadline,
        "captured_at": job.captured_at,
    }


def _application_values(item: Application) -> dict:
    return {
        "application_id": item.id,
        "job_id": item.job_id,
        "status": item.status.value,
        "created_at": item.created_at,
        "updated_at": item.updated_at,
    }


def load_rows(owner: Any, jobs: Sequence[JobPosting], applications: Sequence[Application]) -> None:
    """Replace the copy in the database. The JSON files stay the source."""
    batches = {
        "jobs": [_job_values(job) for job in jobs],
        "applications": [_application_values(item) for item in applications],
    }
    owner.run("BEGIN")
    try:
        for view, rows in batches.items():
            table = f"{DATA}.{_TABLES[view]}"
            owner.run(f"DELETE FROM {table}")
            names = ", ".join(VIEWS[view])
            places = ", ".join(f"CAST(:{name} AS {_TYPES.get(name, 'text')})" for name in VIEWS[view])
            for row in rows:
                owner.run(f"INSERT INTO {table} ({names}) VALUES ({places})", **row)
    except BaseException:
        owner.run("ROLLBACK")
        raise
    owner.run("COMMIT")


_ROLE_CHECK = """
SELECT
  (SELECT bool_or(rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication)
     FROM pg_roles WHERE pg_has_role(current_user, oid, 'MEMBER')),
  EXISTS (SELECT 1 FROM pg_roles WHERE rolname <> current_user
     AND pg_has_role(current_user, oid, 'MEMBER')),
  EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname !~ '^pg_toast'
     AND c.relkind IN ('r', 'v', 'm', 'p', 'f')
     AND has_table_privilege(c.oid, 'INSERT, UPDATE, DELETE, TRUNCATE')),
  EXISTS (SELECT 1 FROM pg_namespace
     WHERE nspname !~ '^pg_' AND has_schema_privilege(oid, 'CREATE')),
  has_database_privilege(current_database(), 'CREATE, TEMPORARY'),
  has_function_privilege('pg_catalog.lo_create(oid)', 'EXECUTE')
"""


class PgReadOnlyDatabase:
    def __init__(self, connection: Any):
        row = connection.run(_ROLE_CHECK)[0]
        if any(row):
            raise UnsafeDatabaseRole(
                "the reader role must be able to read the views and nothing else; "
                "run the schema setup and use a role that has no other rights"
            )
        self._connection = connection

    def query(self, sql: str, limit: int) -> Rows:
        from pg8000.exceptions import DatabaseError, InterfaceError

        self._connection.run("BEGIN READ ONLY")
        try:
            self._connection.run(f"SET LOCAL statement_timeout = {TIMEOUT_MS}")
            # A prepared statement takes one command only, whatever the text holds.
            statement = self._connection.prepare(
                f"SELECT * FROM ({sql}\n) AS answer LIMIT {int(limit) + 1}"
            )
            try:
                rows = statement.run()
                columns = tuple(column["name"] for column in statement.columns)
            finally:
                statement.close()
        except DatabaseError as exc:
            detail = exc.args[0] if exc.args else ""
            message = detail.get("M", "") if isinstance(detail, dict) else str(detail)
            raise QueryFailed(message[:300]) from exc
        except InterfaceError as exc:
            raise QueryFailed(str(exc)[:300]) from exc
        finally:
            self._connection.run("ROLLBACK")
        return Rows(
            columns,
            tuple(tuple(_cell(value) for value in row) for row in rows[:limit]),
            truncated=len(rows) > limit,
        )


def _cell(value: object) -> object:
    return value[:_MAX_CELL] if isinstance(value, str) else value
