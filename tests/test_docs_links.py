"""Layer: test.
Role: Keep docs/LESSONS_FROM_OSS.md honest: pinned links, and code and tests that really exist.
Depends on: the standard library.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LESSONS = (ROOT / "docs" / "LESSONS_FROM_OSS.md").read_text(encoding="utf-8")


def _section(title: str) -> str:
    return LESSONS.split(f"## {title}\n")[1].split("\n## ")[0]


def _rows(title: str) -> list[list[str]]:
    lines = [line for line in _section(title).splitlines() if line.startswith("|")]
    return [[cell.strip() for cell in line.strip("|").split("|")] for line in lines[2:]]


def test_every_github_link_is_pinned_to_a_commit():
    links = re.findall(r"\((https://github\.com/[^)]+)\)", LESSONS)
    assert links
    pinned = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+/(blob|tree)/[0-9a-f]{40}(/|$)")
    assert [link for link in links if not pinned.match(link)] == []


def test_every_applied_idea_names_code_and_a_test_that_exist():
    rows = _rows("Ideas applied")
    assert rows
    for idea, source, here, test in rows:
        assert "https://github.com/" in source, idea
        paths = re.findall(r"`([\w./]+\.py)`", here)
        assert paths, idea
        for path in paths:
            base = ROOT if path.startswith("tests/") else ROOT / "src" / "jobwatch_intake"
            assert (base / path).is_file(), path
        named = re.findall(r"`(tests/[\w/]+\.py)::(\w+)`", test)
        assert named, idea
        for path, name in named:
            assert f"def {name}(" in (ROOT / path).read_text(encoding="utf-8"), name
