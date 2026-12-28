"""Layer: test.
Role: Confirm private runtime data stays out of git.
Depends on: the standard library.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_data_directory_is_gitignored():
    text = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "data/" in text.splitlines()
