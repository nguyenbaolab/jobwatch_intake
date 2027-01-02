"""Layer: test.
Role: The chat and its waiting write survive a restart. The PostgreSQL tests use a temporary
cluster of their own, and one of them kills the real app while a write is waiting.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import httpx2
import pytest
from pg_cluster import OWNER, find_bin, temporary_cluster

from jobwatch_intake.adapters.outbound.pg_checkpoint_store import (
    TABLE,
    OwnChatThreads,
    PgCheckpointStore,
    create_checkpoint_schema,
)
from jobwatch_intake.application.chat import (
    ChatMessage,
    Conversation,
    PendingCall,
    ToolRequest,
    Turn,
)
from jobwatch_intake.application.chat_checkpoint import (
    CheckpointError,
    from_state,
    to_state,
)
from tests.chat_setup import Browser, chatting, free_port, hidden
from tests.mcp_setup import audit_rows
from tests.review_setup import prepared

APP = "jobwatch_app"
JOB_ID = "job-a1abfcca01d0"
DRAFT = f"save draft {JOB_ID}: Hello after a restart."


class MemoryStore:
    def __init__(self):
        self.states: dict[str, dict] = {}
        self.broken = False
        self.saves_left: int | None = None

    def load(self, thread_id):
        if self.broken:
            raise CheckpointError("down")
        return self.states.get(thread_id)

    def save(self, thread_id, state):
        if self.broken or self.saves_left == 0:
            raise CheckpointError("down")
        if self.saves_left is not None:
            self.saves_left -= 1
        self.states[thread_id] = state

    def delete(self, thread_id):
        if self.broken:
            raise CheckpointError("down")
        self.states.pop(thread_id, None)


@contextmanager
def app_over(data: Path, store, cookies=None):
    """One run of the app. Pass an earlier browser's cookies to come back after a restart."""
    from tests.chat_setup import make_chat_web, running

    port = free_port()
    with running(make_chat_web(data, port, checkpoints=store), port):
        base = f"http://127.0.0.1:{port}"
        if cookies is None:
            browser = Browser(base)
        else:
            # The cookie name holds the port, which differs here; a real restart keeps the port.
            browser = Browser.__new__(Browser)
            value = next(iter(cookies.values()))
            browser.http = httpx2.Client(
                base_url=base,
                trust_env=False,
                timeout=30,
                cookies={f"jobwatch_review_{port}": value},
            )
            browser.open()
        try:
            yield browser
        finally:
            browser.close()


def save_rows(data: Path) -> int:
    return sum(row.action == "save_draft" for row in audit_rows(data))


def test_a_restart_keeps_the_chat_and_the_waiting_write(tmp_path: Path):
    prepared(tmp_path)
    store = MemoryStore()
    with app_over(tmp_path, store) as browser:
        browser.send("search data")
        browser.send(DRAFT)
        cookies = dict(browser.http.cookies)
        old_page = browser.page
    assert save_rows(tmp_path) == 0
    with app_over(tmp_path, store, cookies) as browser:
        assert "Confirm this write" in browser.page and "Hello after a restart." in browser.page
        assert "jobwatch_search_jobs" in browser.page
        assert "may already be written" not in browser.page
        # The CSRF token is new: a page from before the restart cannot confirm.
        stale = {"csrf_token": hidden(old_page, "csrf_token")}
        stale["proposal_id"] = hidden(old_page, "proposal_id")
        assert browser.http.post("/chat/confirm", data=stale).status_code == 403
        assert "Done after your Confirm." in browser.confirm()
    assert save_rows(tmp_path) == 1


def test_a_crash_after_the_write_cannot_write_twice(tmp_path: Path):
    prepared(tmp_path)
    store = MemoryStore()
    with app_over(tmp_path, store) as browser:
        browser.send(DRAFT)
        cookies = dict(browser.http.cookies)
        # One save is left: the one before the write. The one after it is lost.
        store.saves_left = 1
        assert "could not be saved" in browser.confirm()
    assert save_rows(tmp_path) == 1
    store.saves_left = None
    with app_over(tmp_path, store, cookies) as browser:
        assert "may already be written" in browser.page
        assert "Done after your Confirm." in browser.confirm()
    assert save_rows(tmp_path) == 1


def test_a_write_does_not_run_when_it_cannot_be_recorded_first(tmp_path: Path):
    prepared(tmp_path)
    store = MemoryStore()
    with app_over(tmp_path, store) as browser:
        browser.send(DRAFT)
        store.broken = True
        response = browser.post(
            "/chat/confirm", {"proposal_id": hidden(browser.page, "proposal_id")}
        )
        assert response.status_code == 503 and "did not run" in response.text
        assert save_rows(tmp_path) == 0
        # Reset must not claim to have forgotten what is still stored.
        page = browser.page
        reset = browser.http.post("/chat/reset", data={"csrf_token": hidden(page, "csrf_token")})
        assert reset.status_code == 503
    store.broken = False
    assert store.states


def test_an_unreadable_store_is_not_shown_as_an_empty_chat(tmp_path: Path):
    prepared(tmp_path)
    store = MemoryStore()
    with app_over(tmp_path, store) as browser:
        browser.send(DRAFT)
        cookies = dict(browser.http.cookies)
    kept = dict(store.states)
    store.broken = True
    with app_over(tmp_path, store, cookies) as browser:
        assert "cannot be opened" in browser.page
    assert store.states == kept
    store.broken = False
    with app_over(tmp_path, store, cookies) as browser:
        assert "Confirm this write" in browser.page
        browser.post("/chat/reset", {})
    assert store.states == {}


def conversation_with_a_waiting_write() -> Conversation:
    request = ToolRequest("call-1", "jobwatch_save_draft", {"job_id": JOB_ID})
    return Conversation(
        turns=[Turn("t1", "save it")],
        history=[
            [
                ChatMessage("user", "my private words \x00 \ud800"),
                ChatMessage("assistant", "", (request,)),
            ]
        ],
        pending=PendingCall("p1", "t1", "call-1", "jobwatch_save_draft", {"job_id": JOB_ID}),
    )


def test_a_conversation_comes_back_as_it_was():
    conversation = conversation_with_a_waiting_write()
    assert from_state(to_state(conversation, "m", True), "m", True) == conversation
    # Gaining the profile withholds nothing.
    assert from_state(to_state(conversation, "m", False), "m", True) == conversation


@pytest.mark.parametrize("model, offers", [("other", True), ("m", False)])
def test_the_history_is_not_carried_to_another_model_or_past_a_withheld_profile(model, offers):
    state = to_state(conversation_with_a_waiting_write(), "m", True)
    restored = from_state(state, model, offers)
    assert "private words" not in str(restored.history)
    assert restored.pending is not None and len(restored.turns) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"format": 99},
        {"turns": []},
        {"history": [[{"role": "user"}]]},
        {"pending": {"id": "p"}},
    ],
)
def test_a_damaged_state_is_refused(change):
    state = {**to_state(conversation_with_a_waiting_write(), "m", True), **change}
    with pytest.raises(CheckpointError):
        from_state(state, "m", True)


def test_a_planted_tool_name_is_refused():
    state = to_state(conversation_with_a_waiting_write(), "m", True)
    state["pending"]["name"] = "delete_everything"
    with pytest.raises(CheckpointError):
        from_state(state, "m", True)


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

        def connect(user: str = APP):
            return pg.Connection(user, host="127.0.0.1", port=port, database="postgres")

        owner = connect(OWNER)
        owner.run(f"CREATE ROLE {APP} LOGIN NOSUPERUSER NOBYPASSRLS")
        create_checkpoint_schema(owner, APP)
        create_checkpoint_schema(owner, APP)  # running it again changes nothing
        owner.close()
        yield connect, port


def test_postgres_keeps_users_apart(cluster):
    connect, _ = cluster
    a = PgCheckpointStore(connect, "user-a")
    b = PgCheckpointStore(connect, "user-b")
    a.save("thread", {"words": "of a \x00"})
    a.save("thread", {"words": "of a, again \x00"})
    assert a.load("thread") == {"words": "of a, again \x00"}
    assert b.load("thread") is None
    b.delete("thread")
    assert a.load("thread") is not None
    # The database itself hides the row, not only the WHERE clause.
    connection = connect()
    assert connection.run(f"SELECT state FROM {TABLE}") == []
    connection.run("SELECT set_config('app.user_id', 'user-b', false)")
    assert connection.run(f"SELECT state FROM {TABLE}") == []
    connection.close()
    a.delete("thread")
    assert a.load("thread") is None


def test_postgres_refuses_the_owner_and_hides_the_driver_message(cluster):
    connect, _ = cluster
    with pytest.raises(CheckpointError, match="row level security"):
        PgCheckpointStore(lambda: connect(OWNER), "user-a").check()

    def gone():
        raise OSError("host=secret-host")

    with pytest.raises(CheckpointError) as caught:
        PgCheckpointStore(gone, "user-a").check()
    assert "secret-host" not in str(caught.value)


def test_the_app_is_killed_with_a_write_waiting(cluster, tmp_path: Path):
    """python -m jobwatch_intake demo --checkpoint, killed, and started again."""
    _, database_port = cluster
    env = {
        **os.environ,
        "JOBWATCH_CHECKPOINT_HOST": "127.0.0.1",
        "JOBWATCH_CHECKPOINT_PORT": str(database_port),
        "JOBWATCH_CHECKPOINT_DATABASE": "postgres",
        "JOBWATCH_CHECKPOINT_ADMIN": OWNER,
        "JOBWATCH_CHECKPOINT_USER": APP,
        "PYTHONIOENCODING": "utf-8",
    }
    command = [sys.executable, "-m", "jobwatch_intake"]
    subprocess.run(command + ["checkpoint-setup"], env=env, check=True, timeout=60)
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    log = tmp_path / "app.log"

    @contextmanager
    def app_process():
        with log.open("ab") as output:
            process = subprocess.Popen(
                command
                + ["demo", "--checkpoint", "--data", str(tmp_path / "data"), "--port", str(port)],
                env=env,
                stdout=output,
                stderr=output,
            )
            try:
                deadline = time.monotonic() + 60
                while True:
                    assert process.poll() is None, log.read_text(errors="replace")
                    assert time.monotonic() < deadline, log.read_text(errors="replace")
                    try:
                        httpx2.get(base + "/", trust_env=False, timeout=2)
                        break
                    except httpx2.HTTPError:
                        time.sleep(0.2)
                yield
            finally:
                # No clean shutdown. Only the process started here.
                process.kill()
                process.wait(timeout=30)

    with app_process():
        browser = Browser(base)
        browser.send(DRAFT)
        assert "Confirm this write" in browser.page
    with pytest.raises(httpx2.HTTPError):
        httpx2.get(base + "/", trust_env=False, timeout=5)
    data = tmp_path / "data"
    assert save_rows(data) == 0
    with app_process():
        browser.open()
        assert "Hello after a restart." in browser.page
        assert "Done after your Confirm." in browser.confirm()
        browser.close()
    assert save_rows(data) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"arguments": ["not", "a", "mapping"]},
        {"attempted": "yes"},
        {"turn_id": "another-turn"},
        {"name": "jobwatch_search_jobs"},
    ],
)
def test_a_waiting_write_the_app_could_not_have_made_is_refused(change):
    state = to_state(conversation_with_a_waiting_write(), "m", True)
    state["pending"] = {**state["pending"], **change}
    with pytest.raises(CheckpointError):
        from_state(state, "m", True)


def test_only_my_stored_chat_is_exported_and_deleted(cluster):
    connect, _ = cluster
    mine = PgCheckpointStore(connect, "user-mine")
    theirs = PgCheckpointStore(connect, "user-theirs")
    mine.save("t1", {"who": "me"})
    theirs.save("t1", {"who": "them"})
    own = OwnChatThreads(mine)
    assert [name for name, _ in own.export()] == ["chat/t1.json"]
    assert b"them" not in own.export()[0][1]
    assert own.delete() == 1 and own.export() == ()
    assert theirs.load("t1") == {"who": "them"}
