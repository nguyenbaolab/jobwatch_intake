"""Layer: adapters.outbound.
Role: Write one JSON document through a temp file, then replace the target.
Depends on: the standard library.
"""

from __future__ import annotations

import json
import os
from pathlib import Path


def write_json(target: Path, payload: object) -> str:
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8", newline="\n")
    os.replace(temporary, target)
    return str(target)


def read_json(target: Path) -> object:
    return json.loads(target.read_text(encoding="utf-8"))
