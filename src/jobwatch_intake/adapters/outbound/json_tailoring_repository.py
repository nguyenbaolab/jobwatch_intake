"""Layer: adapters.outbound.
Role: Write each tailoring record (ids, skill names, and the model's paragraphs) to one JSON file.
Depends on: the standard library, application, and domain.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from jobwatch_intake.adapters.outbound.atomic_json import read_json, write_json
from jobwatch_intake.application.tailor import TailoringRecord, UnreadableTailoring
from jobwatch_intake.domain.application import APPLICATION_ID_PATTERN
from jobwatch_intake.domain.letter_prose import Sentence
from jobwatch_intake.domain.tailoring import TailorPlan

FORMAT = 1
_PLAN_FIELDS = ("letter_units", "skills", "section_order", "lead_units")


def _strings(value: object) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError("expected a list of strings")
    return tuple(value)


def _paragraphs(value: object) -> tuple[tuple[Sentence, ...], ...]:
    if not isinstance(value, list) or not all(isinstance(item, list) for item in value):
        raise ValueError("expected a list of paragraphs")
    return tuple(
        tuple(Sentence(str(item["text"]), _strings(item["lines"])) for item in paragraph)
        for paragraph in value
    )


class JsonTailoringRepository:
    def __init__(self, directory: Path):
        self._directory = directory

    def _target(self, application_id: str) -> Path:
        if APPLICATION_ID_PATTERN.fullmatch(application_id) is None:
            raise UnreadableTailoring("not an application id")
        return self._directory / f"{application_id}.json"

    def get(self, application_id: str) -> TailoringRecord | None:
        target = self._target(application_id)
        if not target.exists():
            return None
        try:
            data = read_json(target)
            if data["format"] != FORMAT or data["application_id"] != application_id:
                raise ValueError("another format or application")
            return TailoringRecord(
                application_id=application_id,
                job_id=str(data["job_id"]),
                plan=TailorPlan(
                    **{name: _strings(data["plan"][name]) for name in _PLAN_FIELDS},
                    # Records made before Claude wrote paragraphs have none.
                    paragraphs=_paragraphs(data["plan"].get("paragraphs", [])),
                ),
                model=str(data["model"]),
                created_at=datetime.fromisoformat(data["created_at"]),
                job_fingerprint=str(data["job_fingerprint"]),
                profile_fingerprint=str(data["profile_fingerprint"]),
            )
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise UnreadableTailoring(f"the stored API result of {application_id} is damaged") from exc

    def save(self, record: TailoringRecord) -> None:
        write_json(
            self._target(record.application_id),
            {
                "format": FORMAT,
                "application_id": record.application_id,
                "job_id": record.job_id,
                "plan": {
                    **{name: list(getattr(record.plan, name)) for name in _PLAN_FIELDS},
                    "paragraphs": [
                        [{"text": item.text, "lines": list(item.lines)} for item in paragraph]
                        for paragraph in record.plan.paragraphs
                    ],
                },
                "model": record.model,
                "created_at": record.created_at.isoformat(),
                "job_fingerprint": record.job_fingerprint,
                "profile_fingerprint": record.profile_fingerprint,
            },
        )
