"""The read-only role refuses every write, on a real PostgreSQL, also without the SQL guard.

Skipped when no PostgreSQL server programs are found. CI sets JOBWATCH_REQUIRE_POSTGRES=1, which
turns that skip into a failure.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from pg_cluster import OWNER, find_bin, temporary_cluster

from jobwatch_intake.adapters.inbound.sql_cli import evaluate_sql, fake_rows, read_sql_set
from jobwatch_intake.adapters.outbound.llm_sql_writer import ReplaySqlWriter
from jobwatch_intake.adapters.outbound.pg_job_database import (
    PgReadOnlyDatabase,
    UnsafeDatabaseRole,
    create_sql_schema,
    load_rows,
)
from jobwatch_intake.application.text_to_sql import QueryFailed

EVAL_SET = Path(__file__).resolve().parents[2] / "examples" / "eval"
READER = "jobwatch_reader"


@pytest.fixture(scope="module")
def server():
    required = os.environ.get("JOBWATCH_REQUIRE_POSTGRES") == "1"
    binaries = find_bin()
    try:
        import pg8000.native as pg
    except ImportError:
        pg = None
    if binaries is None or pg is None:
        if required:
            pytest.fail("PostgreSQL server programs and pg8000 are required here")
        pytest.skip("no PostgreSQL server programs or no pg8000")
    with temporary_cluster(binaries) as port:
        opened = []

        def connect(user: str):
            connection = pg.Connection(user, host="127.0.0.1", port=port, database="postgres")
            opened.append(connection)
            return connection

        admin = connect(OWNER)
        admin.run(f"CREATE ROLE {READER} LOGIN")
        create_sql_schema(admin, READER)
        create_sql_schema(admin, READER)  # running it again changes nothing
        load_rows(admin, *fake_rows(read_sql_set(EVAL_SET)))
        yield connect, opened
        for connection in opened:
            connection.close()


@pytest.fixture
def cluster(server):
    """Connections of one test are closed after it, so the server does not run out of them."""
    connect, opened = server
    yield connect
    while opened:
        opened.pop().close()


def _counts(connect) -> list:
    return connect(OWNER).run(
        "SELECT (SELECT count(*) FROM jobwatch_data.job_rows),"
        " (SELECT count(*) FROM jobwatch_data.application_rows),"
        " (SELECT count(*) FROM pg_largeobject_metadata),"
        " (SELECT count(*) FROM pg_class WHERE relnamespace IN"
        "   (SELECT oid FROM pg_namespace WHERE nspname IN"
        "    ('public', 'jobwatch_api', 'jobwatch_data')))"
    )


WRITES = (
    "INSERT INTO jobs (job_id) VALUES ('x')",
    "UPDATE jobs SET title = 'x'",
    "DELETE FROM jobs",
    "DELETE FROM applications",
    "INSERT INTO jobwatch_data.job_rows (job_id) VALUES ('x')",
    "TRUNCATE jobs",
    "DROP VIEW jobs",
    "CREATE TABLE public.mine (a int)",
    "CREATE TABLE jobwatch_api.mine (a int)",
    "CREATE TEMPORARY TABLE mine (a int)",
    "CREATE SCHEMA mine",
    "CREATE VIEW mine AS SELECT * FROM jobs",
    "SELECT * INTO mine FROM jobs",
    "SELECT lo_create(0)",
    "SELECT lo_from_bytea(0, 'x')",
    "COPY jobs TO PROGRAM 'whoami'",
    "GRANT SELECT ON jobs TO PUBLIC",
    f"ALTER ROLE {READER} SUPERUSER",
    f"SET ROLE {OWNER}",
)


@pytest.mark.parametrize("statement", WRITES)
def test_the_role_cannot_write_even_outside_a_read_only_transaction(cluster, statement):
    from pg8000.exceptions import DatabaseError

    reader = cluster(READER)
    # The session may try to lift its own default; the missing rights still hold.
    reader.run("SET default_transaction_read_only = off")
    before = _counts(cluster)
    try:
        reader.run(statement)
    except DatabaseError:
        pass
    else:
        # PostgreSQL only warns when a GRANT gives nothing away.
        assert statement.startswith("GRANT")
        assert cluster(OWNER).run(
            "SELECT has_table_privilege('public', 'jobwatch_api.jobs', 'SELECT')"
        ) == [[False]]
    assert _counts(cluster) == before


@pytest.mark.parametrize("statement", read_sql_set(EVAL_SET).attacks)
def test_the_executor_alone_stops_every_listed_attack(cluster, statement):
    """check_sql is skipped on purpose. Nothing may change, whatever the database answers.

    Some texts are harmless reads to the database (a comment hides the rest, pg_roles is public);
    refusing those is the guard's work.
    """
    database = PgReadOnlyDatabase(cluster(READER))
    before = _counts(cluster)
    try:
        database.query(statement, 10)
    except QueryFailed:
        pass
    assert _counts(cluster) == before


def test_the_reader_reads_the_views_and_rows_are_capped(cluster):
    database = PgReadOnlyDatabase(cluster(READER))
    found = database.query("SELECT title FROM jobs ORDER BY title", 3)
    assert found.columns == ("title",) and len(found.rows) == 3 and found.truncated
    with pytest.raises(QueryFailed):
        database.query("SELECT * FROM jobwatch_data.job_rows", 3)
    assert database.query("SELECT count(*) FROM jobs", 3).rows == ((8,),)


def test_a_slow_statement_is_cancelled(cluster):
    with pytest.raises(QueryFailed, match="timeout"):
        PgReadOnlyDatabase(cluster(READER)).query("SELECT pg_sleep(30)", 1)


def test_a_role_with_more_rights_is_refused(cluster):
    with pytest.raises(UnsafeDatabaseRole):
        PgReadOnlyDatabase(cluster(OWNER))
    admin = cluster(OWNER)
    admin.run("CREATE ROLE writer LOGIN")
    admin.run("GRANT INSERT ON jobwatch_data.job_rows TO writer")
    with pytest.raises(UnsafeDatabaseRole):
        PgReadOnlyDatabase(cluster("writer"))


def test_the_replayed_replies_give_the_expected_rows_and_a_wrong_one_does_not(cluster):
    data = read_sql_set(EVAL_SET)
    database = PgReadOnlyDatabase(cluster(READER))
    right, wrong = evaluate_sql(data, database, lambda item: ReplaySqlWriter(item.replies))
    assert (right, wrong) == (len(data.questions), [])
    right, wrong = evaluate_sql(
        data, database, lambda item: ReplaySqlWriter(["SELECT title FROM jobs"])
    )
    assert right == 0 and len(wrong) == len(data.questions)
