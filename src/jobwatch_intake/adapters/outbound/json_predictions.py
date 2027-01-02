"""Layer: adapters.outbound.
Role: Read predictions/<job_id>.json files as extractions to score.
Depends on: the standard library, pydantic, application, and domain.

Missing keys take the same empty values as a gold label. Shapes are checked; business rules are not,
because a wrong prediction has to be scored, not rejected.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError

from jobwatch_intake.application.ports import PredictionFailure, Predictions
from jobwatch_intake.domain.gold_label import LanguageNeed, Level, Requirement, WorkMode
from jobwatch_intake.domain.scoring import Extraction


class PredictedLanguageDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requirement: Requirement = Requirement.not_mentioned
    level: Level = Level.unspecified

    def to_domain(self) -> LanguageNeed:
        return LanguageNeed(requirement=self.requirement, level=self.level)


class PredictionFileDTO(BaseModel):
    """The scored fields of a gold label. A misspelled key is refused, not scored as empty."""

    model_config = ConfigDict(extra="forbid")

    job_id: Optional[str] = None
    skills_required: list[str] = Field(default_factory=list)
    skills_preferred: list[str] = Field(default_factory=list)
    finnish: PredictedLanguageDTO = Field(default_factory=PredictedLanguageDTO)
    swedish: PredictedLanguageDTO = Field(default_factory=PredictedLanguageDTO)
    english: PredictedLanguageDTO = Field(default_factory=PredictedLanguageDTO)
    # Strict: EVAL_RULES counts a wrong type as a failed prediction, so "3" is not read as 3.
    experience_years_min: Optional[StrictInt] = None
    city: Optional[str] = None
    work_mode: WorkMode = WorkMode.unspecified
    deadline: Optional[date] = None

    def to_extraction(self, job_id: str) -> Extraction:
        return Extraction(
            job_id=job_id,
            skills_required=tuple(self.skills_required),
            skills_preferred=tuple(self.skills_preferred),
            finnish=self.finnish.to_domain(),
            swedish=self.swedish.to_domain(),
            english=self.english.to_domain(),
            experience_years_min=self.experience_years_min,
            city=self.city,
            work_mode=self.work_mode,
            deadline=self.deadline,
        )


class JsonPredictionSource:
    def __init__(self, directory: Path):
        self._directory = directory

    def predict(self, job_ids: Sequence[str]) -> Predictions:
        """Every file in the directory, so a prediction with no label is reported as such."""
        items: list[Extraction] = []
        failures: list[PredictionFailure] = []
        for path in sorted(self._directory.glob("*.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8-sig"))
                dto = PredictionFileDTO.model_validate(payload)
            except ValidationError as exc:
                failures.append(PredictionFailure(path.stem, f"{path.name}: {_shape(exc)}"))
                continue
            except (OSError, ValueError, RecursionError) as exc:
                failures.append(PredictionFailure(path.stem, f"{path.name} cannot be read: {exc}"))
                continue
            if dto.job_id is not None and dto.job_id != path.stem:
                failures.append(
                    PredictionFailure(path.stem, f"{path.name}: job_id inside is '{dto.job_id}'")
                )
                continue
            items.append(dto.to_extraction(path.stem))
        return Predictions(tuple(items), tuple(failures))


def _shape(exc: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(part) for part in err['loc']) or '(whole file)'}: {err['msg']}"
        for err in exc.errors()
    )
