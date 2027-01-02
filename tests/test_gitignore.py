"""Layer: test.
Role: Confirm private runtime data stays out of git.
Depends on: the standard library.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_data_directory_is_gitignored():
    text = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "data/" in text.splitlines()


def _ignored(name: str) -> bool:
    done = subprocess.run(
        ["git", "check-ignore", "-q", "--no-index", name], cwd=ROOT, check=False
    )
    assert done.returncode in (0, 1)
    return done.returncode == 0


needs_git = pytest.mark.skipif(
    shutil.which("git") is None or not (ROOT / ".git").exists(), reason="needs a git checkout"
)


@needs_git
@pytest.mark.parametrize(
    "name",
    (
        "my-cv.pdf",
        "my-cv.docx",
        "cv.txt",
        "my-data.zip",
        "saved-page.html",
        "my-posting.txt",
        "profile.json",
        "fit_labels.csv",
        "alert.eml",
        ".env",
        "data/profile.json",
    ),
)
def test_files_a_person_makes_here_are_ignored(name):
    assert _ignored(name), name


@needs_git
@pytest.mark.parametrize("name", ("examples/profile.json", "examples/mail/new.eml"))
def test_fictional_examples_can_still_be_added(name):
    assert not _ignored(name), name
