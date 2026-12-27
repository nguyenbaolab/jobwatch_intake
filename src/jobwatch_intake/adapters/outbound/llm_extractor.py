"""Layer: adapters.outbound.
Role: Extract posting requirements through the LLM port.
Depends on: application.
"""

from __future__ import annotations

from jobwatch_intake.application.extract_requirements import ExtractRequirements
from jobwatch_intake.application.llm import LlmClient
from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.scoring import Extraction


class LlmJobExtractor:
    def __init__(self, llm: LlmClient):
        self._use_case = ExtractRequirements(llm)

    def extract(self, job: JobPosting) -> Extraction:
        return self._use_case.extract(job)
