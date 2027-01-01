"""Row level security keeps user A and user B apart, on a real PostgreSQL.

Skipped when no PostgreSQL server programs are found. CI sets JOBWATCH_REQUIRE_POSTGRES=1, which
turns that skip into a failure.
"""

from __future__ import annotations

import os

import pytest
from pg_cluster import OWNER, find_bin, temporary_cluster
from store_contract import check_store_contract

from jobwatch_intake.adapters.outbound.pg_chunk_store import (
    TABLE,
    PgChunkStore,
    UnsafeDatabaseRole,
    create_schema,
)
from jobwatch_intake.domain.chunking import Chunk, DocumentKind, InvalidUser

APP = "jobwatch_app"


@pytest.fixture(scope="module")
def cluster():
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

        owner = connect(OWNER)
        owner.run(f"CREATE ROLE {APP} LOGIN NOSUPERUSER NOBYPASSRLS")
        create_schema(owner, APP)
        create_schema(owner, APP)  # running it again changes nothing
        yield connect
        for connection in opened:
            connection.close()


@pytest.fixture
def app(cluster):
    cluster(OWNER).run(f"TRUNCATE {TABLE}")
    return cluster(APP)


def _put(store: PgChunkStore, user: str, text: str) -> None:
    store.replace(user, "doc", [(Chunk("doc", DocumentKind.note, 0, text), [1.0, 0.0])])


def _bodies(connection) -> list[str]:
    return sorted(row[0] for row in connection.run(f"SELECT body FROM {TABLE}"))


def _as(connection, user: str) -> None:
    connection.run("SELECT set_config('app.user_id', :user_id, false)", user_id=user)


def test_the_postgres_store_keeps_the_contract(app):
    check_store_contract(PgChunkStore(app))


def test_the_database_itself_hides_the_other_user(app):
    store = PgChunkStore(app)
    _put(store, "user-a", "secret of a")
    _put(store, "user-b", "secret of b")
    # No user set, also right after a transaction that had one: nothing is visible.
    assert _bodies(app) == []
    _as(app, "user-a")
    assert _bodies(app) == ["secret of a"]
    app.run(f"DELETE FROM {TABLE} WHERE user_id = 'user-b'")
    _as(app, "user-b")
    assert _bodies(app) == ["secret of b"]


def test_a_user_cannot_write_rows_for_the_other_user(app):
    from pg8000.exceptions import DatabaseError

    _as(app, "user-a")
    with pytest.raises(DatabaseError, match="row-level security"):
        app.run(
            f"INSERT INTO {TABLE} VALUES ('user-b', 'doc', 0, 'note', 'planted', ARRAY[1.0])"
        )


def test_the_application_role_cannot_update_or_lift_the_policy(app):
    from pg8000.exceptions import DatabaseError

    for statement in (
        f"UPDATE {TABLE} SET user_id = 'user-b'",
        f"ALTER TABLE {TABLE} DISABLE ROW LEVEL SECURITY",
        "SET row_security = off; SELECT * FROM " + TABLE,
    ):
        with pytest.raises(DatabaseError):
            app.run(statement)


def test_a_failed_write_is_rolled_back_and_leaves_no_user_behind(app):
    from pg8000.exceptions import DatabaseError

    store = PgChunkStore(app)
    _put(store, "user-a", "kept")
    twice = (Chunk("doc", DocumentKind.note, 0, "new"), [1.0])
    with pytest.raises(DatabaseError):
        store.replace("user-a", "doc", [twice, twice])
    assert _bodies(app) == []
    assert [hit.chunk.text for hit in store.search("user-a", [1.0, 0.0], 5)] == ["kept"]
    with pytest.raises(InvalidUser):
        store.search("", [1.0], 5)


def test_a_role_that_bypasses_the_policy_is_refused(cluster):
    with pytest.raises(UnsafeDatabaseRole):
        PgChunkStore(cluster(OWNER))


def test_a_table_without_forced_row_security_is_refused(cluster, app):
    owner = cluster(OWNER)
    owner.run(f"ALTER TABLE {TABLE} NO FORCE ROW LEVEL SECURITY")
    try:
        with pytest.raises(UnsafeDatabaseRole):
            PgChunkStore(app)
    finally:
        owner.run(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    PgChunkStore(app)


def test_a_member_of_a_superuser_role_is_refused(cluster):
    owner = cluster(OWNER)
    owner.run(f"CREATE ROLE sneaky_app LOGIN IN ROLE {OWNER}")
    try:
        with pytest.raises(UnsafeDatabaseRole):
            PgChunkStore(cluster("sneaky_app"))
    finally:
        owner.run("ALTER ROLE sneaky_app NOLOGIN")


def test_the_owner_of_the_table_is_refused(cluster):
    owner = cluster(OWNER)
    owner.run("CREATE ROLE plain_owner LOGIN")
    owner.run(f"ALTER TABLE {TABLE} OWNER TO plain_owner")
    try:
        with pytest.raises(UnsafeDatabaseRole):
            PgChunkStore(cluster("plain_owner"))
    finally:
        owner.run(f"ALTER TABLE {TABLE} OWNER TO {OWNER}")
