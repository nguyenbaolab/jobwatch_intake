"""Layer: application.
Role: Show, export, and delete what is stored about the one user of this app. Deleting needs the
confirmation word.
Depends on: the standard library.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, Sequence

CONFIRM_WORD = "DELETE"


class NotConfirmed(Exception):
    """The confirmation word was not given, so nothing was deleted."""


class UserDataError(Exception):
    """A place that holds user data could not be read or emptied."""


@dataclass(frozen=True)
class DataGroup:
    name: str
    count: int


class UserDataSource(Protocol):
    """One place that holds data of one user. It never returns or removes another user's."""

    def describe(self) -> Sequence[DataGroup]:
        """What is held now. Raise UserDataError when it cannot be read."""

    def export(self) -> Sequence[tuple[str, bytes]]:
        """(name, content) of everything held. Raise UserDataError instead of leaving a part out."""

    def delete(self) -> int:
        """Remove what is held and return how many items went. Raise UserDataError on a failure."""

    def left(self) -> Sequence[str]:
        """What stays behind after a delete, in words for the person."""


@dataclass(frozen=True)
class Deletion:
    removed: tuple[DataGroup, ...]
    left: tuple[str, ...]


class DescribeUserData:
    def __init__(self, sources: Sequence[UserDataSource]):
        self._sources = sources

    def execute(self) -> tuple[DataGroup, ...]:
        return tuple(group for source in self._sources for group in source.describe())


class ExportUserData:
    def __init__(self, sources: Sequence[UserDataSource]):
        self._sources = sources

    def execute(self) -> tuple[tuple[str, bytes], ...]:
        return tuple(item for source in self._sources for item in source.export())


class DeleteUserData:
    """Sources are emptied in order. A failure stops the rest, so a second try finds them."""

    def __init__(self, sources: Sequence[UserDataSource]):
        self._sources = sources

    def execute(self, confirmation: str) -> Deletion:
        if confirmation != CONFIRM_WORD:
            raise NotConfirmed(f"type {CONFIRM_WORD} to delete; nothing was deleted")
        before = DescribeUserData(self._sources).execute()
        for source in self._sources:
            source.delete()
        left = tuple(note for source in self._sources for note in source.left())
        return Deletion(before, left)
