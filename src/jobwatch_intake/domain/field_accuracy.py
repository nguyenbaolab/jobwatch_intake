"""Layer: domain.
Role: Compare what was read from a job page with what a person says it holds, field by field.
Depends on: the standard library.
"""

from __future__ import annotations

from typing import Mapping, Optional, Sequence

PAGE_FIELDS = (
    "title",
    "company",
    "location",
    "url",
    "language",
    "published_at",
    "deadline",
    "text",
)


def text_is_right(text: str, contains: Sequence[str], excludes: Sequence[str]) -> bool:
    """The posting words are all there and the words of the page around them are not."""
    return all(part in text for part in contains) and not any(part in text for part in excludes)


def score_page(
    expected: Mapping[str, Optional[str]], found: Mapping[str, Optional[str]], text_ok: bool
) -> dict[str, bool]:
    """A value left empty on both sides is right: nothing was invented."""
    return {
        name: text_ok if name == "text" else expected.get(name) == found.get(name)
        for name in PAGE_FIELDS
    }


def field_accuracy(pages: Sequence[Mapping[str, bool]]) -> dict[str, Optional[float]]:
    return {
        name: sum(page[name] for page in pages) / len(pages) if pages else None
        for name in PAGE_FIELDS
    }
