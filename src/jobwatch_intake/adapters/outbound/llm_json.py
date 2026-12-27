"""Layer: adapters.outbound.
Role: Parse a JSON object from an LLM completion, including a markdown fence.
Depends on: the standard library and domain.
"""

from __future__ import annotations

import json
import re

from jobwatch_intake.domain.letter import InvalidLetter

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def parse_llm_object(text: str) -> dict:
    stripped = text.strip() if isinstance(text, str) else ""
    if stripped.startswith("```"):
        stripped = _FENCE.sub("", stripped).strip()
    try:
        data = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise InvalidLetter([("llm", "LLM reply was not JSON")]) from exc
    if not isinstance(data, dict):
        raise InvalidLetter([("llm", "LLM reply was not a JSON object")])
    return data
