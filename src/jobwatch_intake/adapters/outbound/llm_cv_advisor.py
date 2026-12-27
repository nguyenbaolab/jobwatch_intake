"""Layer: adapters.outbound.
Role: Ask the LLM port for CV edits. Suggestions are returned; the CV file is not written.
Depends on: application and domain.
"""

from __future__ import annotations

from typing import Sequence

from jobwatch_intake.adapters.outbound.llm_json import parse_llm_object
from jobwatch_intake.application.llm import LlmClient, LlmMessage
from jobwatch_intake.application.suggest_cv import CvEdit
from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.letter import CvSuggestion, InvalidLetter
from jobwatch_intake.domain.profile import Profile

_SYSTEM = (
    "You suggest CV edits as JSON only. "
    "Each suggestion names an existing section_id and gives before and after text. "
    "Do not claim that the CV was updated."
)


def _prompt(job: JobPosting, profile: Profile) -> str:
    sections = "\n".join(
        f"- {section.id} ({section.kind.value}): {section.text}" for section in profile.sections
    )
    return (
        f"Job title: {job.title}\n"
        f"Company: {job.company}\n"
        f"Posting:\n{job.text}\n\n"
        f"CV sections:\n{sections}\n\n"
        "Return JSON with key suggestions. "
        "Each item has section_id, before, after, and reason."
    )


class LlmCvAdvisor:
    def __init__(self, llm: LlmClient):
        self._llm = llm

    def suggest_edits(self, job: JobPosting, profile: Profile) -> tuple[CvEdit, ...]:
        if profile is None:
            raise InvalidLetter([("profile", "CV suggestions are not created without a CV")])
        completion = self._llm.complete(
            (
                LlmMessage(role="system", content=_SYSTEM),
                LlmMessage(role="user", content=_prompt(job, profile)),
            )
        )
        data = parse_llm_object(completion.text)
        raw = data.get("suggestions")
        if not isinstance(raw, list) or not raw:
            raise InvalidLetter([("suggestions", "at least one CV suggestion is required")])
        edits: list[CvEdit] = []
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                raise InvalidLetter([(f"suggestions[{index}]", "each suggestion must be an object")])
            edits.append(
                CvEdit(
                    section_id=str(item.get("section_id", "")),
                    before=str(item.get("before", "")),
                    after=str(item.get("after", "")),
                    reason=str(item.get("reason", item.get("advice", ""))),
                )
            )
        return tuple(edits)

    def suggest(self, job: JobPosting, profile: Profile) -> Sequence[CvSuggestion]:
        return tuple(edit.as_suggestion() for edit in self.suggest_edits(job, profile))
