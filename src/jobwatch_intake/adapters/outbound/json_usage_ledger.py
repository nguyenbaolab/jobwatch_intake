"""Layer: adapters.outbound.
Role: Append one JSON line for each model use, and read them back. No text is written.
Depends on: the standard library, application, and domain.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import BinaryIO, Iterator, Sequence

from jobwatch_intake.application.llm import LlmUnavailable
from jobwatch_intake.domain.chunking import check_user_id
from jobwatch_intake.domain.usage import UsageEntry

if sys.platform == "win32":
    import msvcrt

    def _try_lock(handle: BinaryIO) -> bool:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def _unlock(handle: BinaryIO) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _try_lock(handle: BinaryIO) -> bool:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return True

    def _unlock(handle: BinaryIO) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


# Longer than one model request is allowed to take, with a few callers ahead.
LOCK_WAIT_SECONDS = 120.0

_log = logging.getLogger(__name__)
_LOCK = threading.Lock()


class JsonUsageLedger:
    def __init__(self, path: Path, lock_wait_seconds: float = LOCK_WAIT_SECONDS):
        self._path = path
        self._lock_wait_seconds = lock_wait_seconds

    @contextmanager
    def exclusive(self, user_id: str) -> Iterator[None]:
        """A file lock beside the ledger, so threads and processes of one user take turns."""
        target = self._lock_path(user_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("ab") as handle:
            deadline = time.monotonic() + self._lock_wait_seconds
            while not _try_lock(handle):
                if time.monotonic() >= deadline:
                    raise LlmUnavailable("another model call of this user is still running")
                time.sleep(0.05)
            try:
                yield
            finally:
                _unlock(handle)

    def _lock_path(self, user_id: str) -> Path:
        return self._path.with_name(f"{self._path.stem}-{check_user_id(user_id)}.lock")

    def rows_of(self, user_id: str) -> list[str]:
        """The raw lines of one user. Raise OSError when the ledger cannot be read."""
        return [line for line, owner in self._lines() if owner == user_id]

    def remove_user(self, user_id: str) -> int:
        """Rewrite the ledger without one user's lines. Lines of others stay as they are.

        A line that cannot be read names nobody and stays too.
        """
        with _LOCK:
            try:
                self._lock_path(user_id).unlink(missing_ok=True)
            except OSError:
                pass  # A call is holding it. It carries no data and is named as left behind.
            lines = self._lines()
            kept = [line for line, owner in lines if owner != user_id]
            removed = len(lines) - len(kept)
            if not removed:
                return 0
            if not kept:
                self._path.unlink()
                return removed
            temporary = self._path.with_name(self._path.name + ".tmp")
            temporary.write_text(
                "".join(f"{line}\n" for line in kept),
                encoding="utf-8",
                errors="surrogateescape",
                newline="\n",
            )
            os.replace(temporary, self._path)
            return removed

    def _lines(self) -> list[tuple[str, str | None]]:
        try:
            text = self._path.read_text(encoding="utf-8", errors="surrogateescape")
        except FileNotFoundError:
            return []
        found = []
        for line in text.split("\n"):
            if not line:
                continue
            try:
                row = json.loads(line)
                owner = row.get("user_id") if isinstance(row, dict) else None
            except (ValueError, RecursionError):
                owner = None
            found.append((line, owner if isinstance(owner, str) else None))
        return found

    def append(self, entry: UsageEntry) -> None:
        row = {**asdict(entry), "at": entry.at.isoformat()}
        try:
            with _LOCK:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                with self._path.open("a", encoding="utf-8", newline="\n") as handle:
                    handle.write(json.dumps(row) + "\n")
        except OSError:
            # The model has already answered; its result is not thrown away.
            _log.warning("the usage ledger could not be written", exc_info=True)

    def check_writable(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("a", encoding="utf-8"):
            pass

    def entries(self) -> Sequence[UsageEntry]:
        try:
            lines = self._path.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return []
        found = []
        damaged = 0
        for line in lines:
            try:
                row = json.loads(line)
                row["at"] = datetime.fromisoformat(row["at"])
                found.append(UsageEntry(**row))
            except (ValueError, TypeError, KeyError):
                damaged += 1
        if damaged:
            _log.warning("%d damaged line(s) in the usage ledger are not counted", damaged)
        return found
