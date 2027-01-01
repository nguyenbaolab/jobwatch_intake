"""Layer: adapters.outbound.
Role: Keep model replies about postings, one JSON file for each request hash. The directory may be
shared by the users of one machine: whoever can write it can plant a reply, which then goes
through the same checks as a reply from the model.
Depends on: the standard library.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from pathlib import Path

_KEY = re.compile(r"^[0-9a-f]{64}$")
MAX_REPLY_BYTES = 1_000_000
_log = logging.getLogger(__name__)


class JsonReplyCache:
    def __init__(self, directory: Path):
        self._directory = directory

    def _path(self, key: str) -> Path:
        if _KEY.fullmatch(key) is None:
            raise ValueError("a cache key is a sha256 hex string")
        return self._directory / f"{key}.json"

    def get(self, key: str) -> str | None:
        path = self._path(key)
        try:
            if path.stat().st_size > MAX_REPLY_BYTES:
                return None
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            return None
        reply = data.get("reply") if isinstance(data, dict) else None
        return reply if isinstance(reply, str) else None

    def put(self, key: str, reply: str) -> None:
        target = self._path(key)
        try:
            self._directory.mkdir(parents=True, exist_ok=True)
            # A name of its own: two processes may store the same key at once.
            handle, name = tempfile.mkstemp(dir=self._directory, suffix=".tmp")
            with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
                json.dump({"reply": reply}, stream)
            try:
                os.replace(name, target)
            except OSError:
                Path(name).unlink(missing_ok=True)
                raise
        except OSError:
            _log.warning("the reply cache could not be written", exc_info=True)
