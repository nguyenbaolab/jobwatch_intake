"""Layer: adapters.outbound.
Role: Write one JSON document through a temp file, then replace the target.
Depends on: the standard library.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path


def write_json(target: Path, payload: object) -> str:
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    # A name of its own, so two writers never share a temp file.
    handle, name = tempfile.mkstemp(dir=target.parent, prefix=f"{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        os.replace(name, target)
    finally:
        Path(name).unlink(missing_ok=True)
    return str(target)


def read_json(target: Path) -> object:
    return json.loads(target.read_text(encoding="utf-8"))
