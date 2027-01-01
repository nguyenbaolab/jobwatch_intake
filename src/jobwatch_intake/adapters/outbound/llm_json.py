"""Layer: adapters.outbound.
Role: Parse a JSON object from an LLM completion, including a markdown fence.
Depends on: the standard library, application, and openai_llm.
"""

from __future__ import annotations

import json
import re

from jobwatch_intake.adapters.outbound.openai_llm import well_formed
from jobwatch_intake.application.llm import InvalidReply

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


class InvalidLlmReply(InvalidReply):
    """The model answered, but the reply breaks the format it was asked for."""


def parse_llm_object(text: str) -> dict:
    stripped = text.strip() if isinstance(text, str) else ""
    if stripped.startswith("```"):
        stripped = _FENCE.sub("", stripped).strip()
    try:
        # Escapes inside the reply are decoded here, so the values are cleaned after parsing.
        data = well_formed(json.loads(stripped))
    except (json.JSONDecodeError, RecursionError) as exc:
        raise InvalidLlmReply("LLM reply was not JSON") from exc
    if not isinstance(data, dict):
        raise InvalidLlmReply("LLM reply was not a JSON object")
    return data
