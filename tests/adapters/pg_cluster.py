"""Layer: test.
Role: A throwaway PostgreSQL cluster in a temporary directory, listening on 127.0.0.1 only.
Depends on: the standard library and the PostgreSQL server programs.

It never touches an installed service or an existing cluster. It trusts local connections, so it
holds fake data only, and it is stopped and deleted when the tests end.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

OWNER = "jobwatch_owner"


def find_bin() -> Path | None:
    """JOBWATCH_PG_BIN, then PATH, then the usual Linux and Windows install directories."""
    if configured := os.environ.get("JOBWATCH_PG_BIN"):
        return Path(configured)
    if found := shutil.which("initdb"):
        return Path(found).parent
    candidates = [
        *Path("/usr/lib/postgresql").glob("*/bin"),
        *Path("C:/Program Files/PostgreSQL").glob("*/bin"),
    ]
    versions = [path for path in candidates if path.parent.name.isdigit()]
    return max(versions, key=lambda path: int(path.parent.name), default=None)


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _run(*command: object) -> None:
    # No pipes: on Windows the server would inherit them and the call would never return.
    subprocess.run(
        [str(part) for part in command],
        check=True,
        timeout=120,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


@contextmanager
def temporary_cluster(binaries: Path) -> Iterator[int]:
    """Yield the port of a running, empty cluster."""
    root = Path(tempfile.mkdtemp(prefix="jobwatch-pg-"))
    data = root / "data"
    try:
        _run(binaries / "initdb", "-D", data, "-U", OWNER, "-A", "trust", "-E", "UTF8",
             "--locale=C", "--no-sync")
        port = _free_port()
        with (data / "postgresql.conf").open("a", encoding="utf-8") as conf:
            conf.write(
                f"\nport = {port}\nlisten_addresses = '127.0.0.1'\n"
                "unix_socket_directories = ''\nfsync = off\n"
            )
        try:
            _run(binaries / "pg_ctl", "-D", data, "-l", root / "server.log", "-w", "start")
            yield port
        finally:
            if (data / "postmaster.pid").exists():
                _run(binaries / "pg_ctl", "-D", data, "-m", "fast", "-w", "stop")
    finally:
        shutil.rmtree(root, ignore_errors=True)
