"""Layer: adapters.outbound.
Role: The user's data in the local files and in the usage ledger. Only files this app is known to
write or read are touched; anything else in the directory stays and is named. Nothing is removed
by deleting a whole directory tree, and nothing outside the directory is followed.
Depends on: the standard library, application, and json_usage_ledger.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Sequence

from jobwatch_intake.adapters.outbound.json_usage_ledger import JsonUsageLedger
from jobwatch_intake.application.user_data import DataGroup, UserDataError

# (group, directory inside the data directory, pattern of the whole file name). A ".tmp" file is
# what an interrupted write leaves behind, and it holds the same data.
_FILES: tuple[tuple[str, str, str], ...] = (
    ("profile (your CV)", "", r"profile\.json"),
    ("saved postings", "jobs", r"job-[0-9a-f]{12}\.json"),
    ("applications", "applications", r"app-[0-9a-f]{12}\.json"),
    ("letter and text drafts", "drafts", r".+\.json"),
    ("review packets", "reviews", r"app-[0-9a-f]{12}\.json"),
    ("API letter choices", "tailored", r"app-[0-9a-f]{12}\.json"),
    ("your notes", "notes", r".+\.txt"),
    ("unfinished mail postings", "mail_incomplete", r"job-[0-9a-f]{12}\.txt"),
    ("your fit answers", "", r"fit_labels\.csv"),
    ("mail counters and fetch log", "", r"mail_stats\.json|mail_fetch\.(log|lock)"),
    ("matching results", "eval_runs", r".+\.match\.json"),
    ("repeated-request keys", "", r"idempotency\.json"),
    ("audit log", "", r"audit\.jsonl"),
    ("chat timing log", "", r"chat_log\.jsonl"),
)
_CACHE = ("cached model replies", "llm_cache", r"([0-9a-f]{64}\.json|.+\.tmp)")


class LocalFiles:
    def __init__(self, data_dir: Path, own_cache: bool):
        """own_cache is False when the reply cache is shared, so that it is left alone."""
        self._data = data_dir
        self._kinds = (*_FILES, _CACHE) if own_cache else _FILES
        self._own_cache = own_cache

    def _inside(self, path: Path) -> bool:
        """A real file of this directory: not a link, and not reached through one that leaves it."""
        return (
            not path.is_symlink()
            and path.is_file()
            and path.resolve().is_relative_to(self._data.resolve())
        )

    def _found(self) -> list[tuple[str, Path]]:
        found = []
        try:
            for group, folder, pattern in self._kinds:
                directory = self._data / folder
                if not directory.is_dir():
                    continue
                # "x.json.tmp", or "x.json.<8 random characters>.tmp".
                name = re.compile(rf"(?:{pattern})((\.[a-z0-9_]{{8}})?\.tmp)?")
                found += [
                    (group, path)
                    for path in sorted(directory.iterdir())
                    if name.fullmatch(path.name) and self._inside(path)
                ]
        except OSError as exc:
            raise UserDataError(f"the data directory cannot be read: {exc}") from exc
        return found

    def describe(self) -> Sequence[DataGroup]:
        counts: dict[str, int] = {}
        for group, _ in self._found():
            counts[group] = counts.get(group, 0) + 1
        return tuple(DataGroup(group, count) for group, count in counts.items())

    def export(self) -> Sequence[tuple[str, bytes]]:
        try:
            return tuple(
                (path.relative_to(self._data).as_posix(), path.read_bytes())
                for _, path in self._found()
            )
        except OSError as exc:
            raise UserDataError(f"a file cannot be read: {exc}") from exc

    def delete(self) -> int:
        found = self._found()
        failed = []
        for _, path in found:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                failed.append(path.name)
        if failed:
            raise UserDataError(
                f"{len(failed)} file(s) could not be deleted: {', '.join(failed[:5])}. "
                "Close what uses them and delete again."
            )
        for folder in {folder for _, folder, _ in self._kinds if folder}:
            try:
                # Only an empty directory goes.
                (self._data / folder).rmdir()
            except OSError:
                pass
        return len(found)

    def left(self) -> Sequence[str]:
        try:
            names = sorted(item.name for item in self._data.iterdir()) if self._data.is_dir() else []
        except OSError as exc:
            raise UserDataError(f"the data directory cannot be read: {exc}") from exc
        notes = []
        if names:
            notes.append(f"Still in the data directory, not removed: {', '.join(names)}")
        if not self._own_cache:
            notes.append(
                "The shared reply cache stays: it holds replies about postings, made without "
                "anyone's profile."
            )
        return tuple(notes)


class OwnUsageRows:
    """The lines of one user in a ledger that other users may share."""

    def __init__(self, ledger: JsonUsageLedger, user_id: str):
        self._ledger = ledger
        self._user_id = user_id

    def _rows(self) -> list[str]:
        try:
            return self._ledger.rows_of(self._user_id)
        except OSError as exc:
            raise UserDataError(f"the usage ledger cannot be read: {exc}") from exc

    def describe(self) -> Sequence[DataGroup]:
        rows = self._rows()
        return (DataGroup("your model usage lines", len(rows)),) if rows else ()

    def export(self) -> Sequence[tuple[str, bytes]]:
        rows = self._rows()
        if not rows:
            return ()
        text = "".join(f"{row}\n" for row in rows)
        return (("my-usage.jsonl", text.encode("utf-8", "surrogateescape")),)

    def delete(self) -> int:
        try:
            return self._ledger.remove_user(self._user_id)
        except OSError as exc:
            raise UserDataError(f"the usage ledger cannot be changed: {exc}") from exc

    def left(self) -> Sequence[str]:
        return ()
