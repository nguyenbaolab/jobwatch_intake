"""Layer: test.
Role: The SQL commands open no connection unless every setting is given, and report a missing
folder or server in one line.
Depends on: the command line.
"""

from pathlib import Path

import pytest

from jobwatch_intake.__main__ import main

EVAL_SET = Path(__file__).resolve().parents[2] / "examples" / "eval"
SETTINGS = {
    "JOBWATCH_SQL_HOST": "127.0.0.1",
    # Nothing listens on port 1.
    "JOBWATCH_SQL_PORT": "1",
    "JOBWATCH_SQL_DATABASE": "jobwatch",
    "JOBWATCH_SQL_ADMIN": "admin_role",
    "JOBWATCH_SQL_READER": "reader_role",
}


@pytest.fixture
def unconfigured(monkeypatch):
    """No JOBWATCH_SQL_ variable is set, and any attempt to connect is recorded."""
    native = pytest.importorskip("pg8000.native")
    for name in (*SETTINGS, "JOBWATCH_SQL_ADMIN_PASSWORD", "JOBWATCH_SQL_READER_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    opened = []

    def refuse(*args, **kwargs):
        opened.append((args, kwargs))
        raise AssertionError("a connection was opened")

    monkeypatch.setattr(native, "Connection", refuse)
    return opened


def _command(name: str, tmp_path: Path) -> list[str]:
    (tmp_path / "jobs").mkdir(exist_ok=True)
    return {
        "ask": ["ask", "--sql", "SELECT 1"],
        "sql-load": ["sql-load", "--data", str(tmp_path)],
        "eval sql": ["eval", "sql", "--replace-rows", "--set", str(EVAL_SET)],
    }[name]


COMMANDS = ("ask", "sql-load", "eval sql")


@pytest.mark.parametrize("command", COMMANDS)
def test_without_settings_nothing_is_connected(command, unconfigured, tmp_path, capsys):
    assert main(_command(command, tmp_path)) == 2
    error = capsys.readouterr().err.strip()
    assert "JOBWATCH_SQL_HOST" in error and "\n" not in error
    assert unconfigured == []


@pytest.mark.parametrize(
    ("command", "missing"),
    [
        (command, name)
        for command, needed in (
            ("ask", ("HOST", "PORT", "DATABASE", "READER")),
            ("sql-load", ("HOST", "PORT", "DATABASE", "ADMIN", "READER")),
            ("eval sql", ("HOST", "PORT", "DATABASE", "ADMIN", "READER")),
        )
        for name in needed
    ],
)
def test_one_missing_setting_is_enough_to_stop(
    command, missing, unconfigured, monkeypatch, tmp_path, capsys
):
    for name, value in SETTINGS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv(f"JOBWATCH_SQL_{missing}", "")
    assert main(_command(command, tmp_path)) == 2
    assert f"set JOBWATCH_SQL_{missing}" in capsys.readouterr().err
    assert unconfigured == []


def test_loading_a_folder_without_postings_stops_before_the_database(
    unconfigured, tmp_path, capsys
):
    assert main(["sql-load", "--data", str(tmp_path)]) == 2
    assert "No saved postings folder" in capsys.readouterr().err
    assert unconfigured == []


def test_an_unreachable_server_is_one_message(monkeypatch, capsys):
    for name, value in SETTINGS.items():
        monkeypatch.setenv(name, value)
    assert main(["ask", "--sql", "SELECT 1"]) == 2
    assert "cannot connect to PostgreSQL" in capsys.readouterr().err
