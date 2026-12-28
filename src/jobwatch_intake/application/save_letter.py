"""Layer: application.
Role: Store a letter draft internally. Saving never sends the letter.
Depends on: domain and the ports.
"""

from __future__ import annotations

from jobwatch_intake.application.ports import Clock, DraftRepository, LetterDraft
from jobwatch_intake.domain.letter import CoverLetter


def draft_id_for(application_id: str) -> str:
    return "draft-" + application_id.removeprefix("app-")


class SaveLetter:
    def __init__(self, drafts: DraftRepository, clock: Clock):
        self._drafts = drafts
        self._clock = clock

    def execute(self, job_id: str, application_id: str, letter: CoverLetter) -> LetterDraft:
        stored = LetterDraft(
            id=draft_id_for(application_id),
            job_id=job_id,
            application_id=application_id,
            letter=letter,
            saved_at=self._clock.now(),
            status="draft",
        )
        self._drafts.save(stored)
        return stored
