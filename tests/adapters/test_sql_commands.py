"""Layer: test.
Role: The SQL commands report a missing folder or server, and change nothing then.
Depends on: the command line.
"""

from jobwatch_intake.__main__ import main


def test_loading_a_folder_without_postings_stops_before_the_database(tmp_path, capsys):
    assert main(["sql-load", "--data", str(tmp_path)]) == 2
    assert "No saved postings folder" in capsys.readouterr().err


def test_an_unreachable_server_is_one_message(monkeypatch, capsys):
    monkeypatch.setenv("JOBWATCH_SQL_PORT", "1")
    assert main(["ask", "--sql", "SELECT 1"]) == 2
    assert "cannot connect to PostgreSQL" in capsys.readouterr().err
