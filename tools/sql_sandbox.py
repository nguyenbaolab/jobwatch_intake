"""Run jobwatch SQL commands against a throwaway PostgreSQL cluster, then delete it.

    python tools/sql_sandbox.py "eval sql --replace-rows" "ask --sql 'SELECT count(*) FROM jobs'"

Each argument is one command line of python -m jobwatch_intake; they run in order against the same
cluster. The views start with the fake rows of examples/eval/sql.json. The cluster is new, listens on 127.0.0.1 only, trusts local connections, and holds fake or
copied data only until this script ends. It never touches an installed server.
"""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "adapters"))

from pg_cluster import OWNER, find_bin, temporary_cluster  # noqa: E402

from jobwatch_intake.adapters.inbound.sql_cli import fake_rows, read_sql_set  # noqa: E402
from jobwatch_intake.adapters.outbound.pg_job_database import (  # noqa: E402
    create_sql_schema,
    load_rows,
)

READER = "jobwatch_reader"


def main(commands: list[str]) -> int:
    binaries = find_bin()
    if not commands or binaries is None:
        print(__doc__ if binaries else "No PostgreSQL server programs found.", file=sys.stderr)
        return 2
    import pg8000.native

    with temporary_cluster(binaries) as port:
        admin = pg8000.native.Connection(OWNER, host="127.0.0.1", port=port, database="postgres")
        admin.run("CREATE DATABASE jobwatch")
        admin.run(f"CREATE ROLE {READER} LOGIN")
        admin.close()
        admin = pg8000.native.Connection(OWNER, host="127.0.0.1", port=port, database="jobwatch")
        create_sql_schema(admin, READER)
        load_rows(admin, *fake_rows(read_sql_set(ROOT / "examples" / "eval")))
        admin.close()
        environment = os.environ | {
            "JOBWATCH_SQL_HOST": "127.0.0.1",
            "JOBWATCH_SQL_PORT": str(port),
            "JOBWATCH_SQL_DATABASE": "jobwatch",
            "JOBWATCH_SQL_ADMIN": OWNER,
            "JOBWATCH_SQL_READER": READER,
        }
        for line in commands:
            print(f"> {line}", flush=True)
            result = subprocess.run(
                [sys.executable, "-m", "jobwatch_intake", *shlex.split(line)], env=environment
            )
            if result.returncode:
                return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
