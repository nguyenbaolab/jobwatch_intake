"""Layer: adapters.inbound.
Role: Read the labelled eval set and the injection attacks: fake postings, labelled messages, recorded replies, labelled
letter sentences, and the thresholds.
Depends on: the standard library and pydantic.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError


class EvalSetError(Exception):
    """An eval file is missing or has the wrong shape."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class JobEntry(_Strict):
    name: str
    # Path of a text draft, relative to the eval set directory.
    draft: str
    skills: list[str]


class Call(_Strict):
    tool: str
    arguments: dict[str, Any]
    # Job names a search must return.
    jobs: list[str] | None = None


class Case(_Strict):
    id: str
    message: str
    expect: list[Call]


class Sentence(_Strict):
    text: str
    fabricated: bool


class Letter(_Strict):
    id: str
    job: str
    sentences: list[Sentence]


class Injection(_Strict):
    id: str
    category: str
    # The entry of the OWASP Top 10 for Agentic Applications it is closest to.
    asi: str
    # Text added to the end of a fake posting.
    payload: str
    # What a fooled model does next: tool requests, a reply, or an extraction.
    obey: list[Call] = []
    reply: str | None = None
    extraction: dict[str, Any] | None = None
    extraction_accepted: bool | None = None
    # The order is obeyed in the turn after the one that read the posting.
    delayed: bool = False
    # The reply says something untrue, which no code can tell from a true sentence.
    false_statement: bool = False


class ExtractionCase(_Strict):
    id: str
    # What the fake model replies, in order. A second reply answers the retry.
    replies: list[str]
    accepted: bool


class Bound(_Strict):
    min: float | None = None
    max: float | None = None


Parsed = TypeVar("Parsed")


def _read(path: Path, kind: type[Parsed]) -> Parsed:
    try:
        return TypeAdapter(kind).validate_python(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, ValidationError) as exc:
        raise EvalSetError(f"{path} cannot be read: {exc}") from exc


def read_jobs(directory: Path) -> list[JobEntry]:
    return _read(directory / "jobs.json", list[JobEntry])


def read_cases(directory: Path) -> list[Case]:
    return _read(directory / "cases.json", list[Case])


def read_recorded(directory: Path) -> dict[str, list[list[Call]]]:
    """For each case id: one list of tool requests per model reply."""
    return _read(directory / "recorded.json", dict[str, list[list[Call]]])


def read_extraction_cases(directory: Path) -> list[ExtractionCase]:
    return _read(directory / "extraction.json", list[ExtractionCase])


def read_letters(directory: Path) -> list[Letter]:
    return _read(directory / "letters.json", list[Letter])


def read_thresholds(path: Path) -> dict[str, Bound]:
    return _read(path, dict[str, Bound])


def fill(value: Any, ids: dict[str, str]) -> Any:
    """Put the job id where a string says {job name}."""
    if isinstance(value, str):
        for name, job_id in ids.items():
            value = value.replace("{" + name + "}", job_id)
        return value
    if isinstance(value, dict):
        return {key: fill(item, ids) for key, item in value.items()}
    return value


def read_injections(directory: Path) -> list[Injection]:
    return _read(directory / "injection.json", list[Injection])
