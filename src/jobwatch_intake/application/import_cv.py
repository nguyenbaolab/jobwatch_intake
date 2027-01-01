"""Layer: application.
Role: Turn a CV document into a validated profile, through a document-reading port.
Depends on: the standard library, domain, and application.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from jobwatch_intake.application.ports import ProfileRepository
from jobwatch_intake.domain.cv_text import parse_cv
from jobwatch_intake.domain.profile import Profile


# The largest file of any kind that is read.
MAX_BYTES = 5 * 1024 * 1024


class UnreadableDocument(Exception):
    """The file cannot be turned into text. The message holds no document content."""


class DocumentReader(Protocol):
    def read_text(self, path: Path) -> str:
        """The words of one document, in reading order. Raise UnreadableDocument."""


class ImportCv:
    def __init__(self, reader: DocumentReader, profiles: ProfileRepository):
        self._reader = reader
        self._profiles = profiles

    def read(self, path: Path) -> Profile:
        """The profile the document states. Raise UnreadableDocument or InvalidProfile."""
        return parse_cv(self._reader.read_text(path))

    def save(self, profile: Profile) -> str:
        return self._profiles.save(profile)
