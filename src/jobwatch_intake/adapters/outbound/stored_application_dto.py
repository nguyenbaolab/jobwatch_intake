"""Layer: adapters.outbound.
Role: JSON shape of one stored application, letter draft, and text draft.
Depends on: pydantic and domain.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from jobwatch_intake.application.ports import LetterDraft, TextDraft
from jobwatch_intake.domain.application import Application, ApplicationStatus
from jobwatch_intake.domain.letter import CoverLetter


class StoredApplicationDTO(BaseModel):
    model_config = ConfigDict(extra="forbid", title="Application")

    id: str
    job_id: str
    status: Literal["draft", "submitted", "interview", "rejected", "offer"]
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_application(cls, application: Application) -> StoredApplicationDTO:
        return cls(
            id=application.id,
            job_id=application.job_id,
            status=application.status.value,
            created_at=application.created_at,
            updated_at=application.updated_at,
        )

    def to_application(self) -> Application:
        return Application(
            id=self.id,
            job_id=self.job_id,
            status=ApplicationStatus(self.status),
            created_at=self.created_at,
            updated_at=self.updated_at,
        )


class CoverLetterDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str
    body: str
    section_ids: list[str]


class StoredDraftDTO(BaseModel):
    model_config = ConfigDict(extra="forbid", title="LetterDraft")

    id: str
    job_id: str
    application_id: str
    letter: CoverLetterDTO
    saved_at: datetime
    status: Literal["draft"] = "draft"

    @classmethod
    def from_draft(cls, draft: LetterDraft) -> StoredDraftDTO:
        return cls(
            id=draft.id,
            job_id=draft.job_id,
            application_id=draft.application_id,
            letter=CoverLetterDTO(
                job_id=draft.letter.job_id,
                body=draft.letter.body,
                section_ids=list(draft.letter.section_ids),
            ),
            saved_at=draft.saved_at,
            status="draft",
        )

    def to_draft(self) -> LetterDraft:
        letter = CoverLetter(
            job_id=self.letter.job_id,
            body=self.letter.body,
            section_ids=tuple(self.letter.section_ids),
        )
        return LetterDraft(
            id=self.id,
            job_id=self.job_id,
            application_id=self.application_id,
            letter=letter,
            saved_at=self.saved_at,
            status=self.status,
        )


class StoredTextDraftDTO(BaseModel):
    model_config = ConfigDict(extra="forbid", title="TextDraft")

    id: str
    job_id: str
    application_id: str
    text: str
    saved_at: datetime
    status: Literal["draft"] = "draft"

    @classmethod
    def from_draft(cls, draft: TextDraft) -> StoredTextDraftDTO:
        return cls(
            id=draft.id,
            job_id=draft.job_id,
            application_id=draft.application_id,
            text=draft.text,
            saved_at=draft.saved_at,
            status="draft",
        )

    def to_draft(self) -> TextDraft:
        return TextDraft(
            id=self.id,
            job_id=self.job_id,
            application_id=self.application_id,
            text=self.text,
            saved_at=self.saved_at,
            status=self.status,
        )
