"""Layer: adapters.outbound.
Role: Keep the mail counters in one JSON file, and let one fetch run at a time.
Depends on: the standard library, application, and atomic_json.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Iterator

from jobwatch_intake.adapters.outbound.atomic_json import read_json, write_json
from jobwatch_intake.application.ingest_alerts import MailError
from jobwatch_intake.application.mail_fetch import LastRun, MailBusy, MailCounts, MailStats

if os.name == "nt":
    import msvcrt

    def _lock(handle: int) -> None:
        msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)

else:
    import fcntl

    def _lock(handle: int) -> None:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)


class JsonMailStats:
    def __init__(self, data_dir: Path):
        self._file = data_dir / "mail_stats.json"
        self._lock_file = data_dir / "mail_fetch.lock"

    def load(self) -> MailStats:
        if not self._file.exists():
            return MailStats()
        try:
            data = read_json(self._file)
            last = data["last_run"]
            return MailStats(
                MailCounts(**data["totals"]),
                frozenset(data["seen"]),
                None
                if last is None
                else LastRun(
                    datetime.fromisoformat(last["at"]), MailCounts(**last["counts"]), last["error"]
                ),
            )
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise MailError(f"the counters file {self._file} cannot be read") from exc

    def save(self, stats: MailStats) -> None:
        last = stats.last_run
        payload = {
            "totals": asdict(stats.totals),
            "seen": sorted(stats.seen),
            "last_run": None
            if last is None
            else {"at": last.at.isoformat(), "counts": asdict(last.counts), "error": last.error},
        }
        try:
            write_json(self._file, payload)
        except OSError as exc:
            raise MailError(f"the counters file {self._file} cannot be written") from exc

    @contextmanager
    def lock(self) -> Iterator[None]:
        # The system drops the lock when the process ends, so a crash leaves nothing to clean up.
        try:
            self._lock_file.parent.mkdir(parents=True, exist_ok=True)
            handle = os.open(self._lock_file, os.O_RDWR | os.O_CREAT)
        except OSError as exc:
            raise MailError(f"the lock file {self._lock_file} cannot be opened") from exc
        try:
            try:
                _lock(handle)
            except OSError as exc:
                raise MailBusy("another mail fetch is running") from exc
            yield
        finally:
            os.close(handle)
