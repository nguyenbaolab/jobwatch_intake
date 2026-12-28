"""Layer: adapters.outbound.
Role: Write each letter draft or text draft to one JSON file. Nothing is sent.
Depends on: the standard library, application, and the stored-draft DTO.
"""

from __future__ import annotations

from pathlib import Path

from jobwatch_intake.adapters.outbound.atomic_json import read_json, write_json
from jobwatch_intake.adapters.outbound.stored_application_dto import (
    StoredDraftDTO,
    StoredTextDraftDTO,
)
from jobwatch_intake.application.ports import LetterDraft, TextDraft, UnreadableDraft


class JsonDraftRepository:
    def __init__(self, directory: Path):
        self._directory = directory

    def _target(self, draft_id: str) -> Path:
        return self._directory / f"{draft_id}.json"

    def get(self, draft_id: str) -> LetterDraft | None:
        target = self._target(draft_id)
        if not target.exists():
            return None
        return StoredDraftDTO.model_validate(read_json(target)).to_draft()

    def save(self, draft: LetterDraft) -> str:
        payload = StoredDraftDTO.from_draft(draft).model_dump(mode="json")
        return write_json(self._target(draft.id), payload)

    def get_text(self, draft_id: str) -> TextDraft | None:
        target = self._target(draft_id)
        if not target.exists():
            return None
        try:
            return StoredTextDraftDTO.model_validate(read_json(target)).to_draft()
        except (OSError, ValueError) as exc:
            raise UnreadableDraft(f"text draft {draft_id} cannot be read") from exc

    def save_text(self, draft: TextDraft) -> str:
        payload = StoredTextDraftDTO.from_draft(draft).model_dump(mode="json")
        return write_json(self._target(draft.id), payload)
