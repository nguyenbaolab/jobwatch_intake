"""Layer: adapters.outbound.
Role: Summarize a posting through the LLM port.
Depends on: application.
"""

from __future__ import annotations

from jobwatch_intake.application.llm import LlmClient
from jobwatch_intake.application.summarize_job import SummarizeJob
from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.summary import JobSummary


class LlmJobSummarizer:
    def __init__(self, llm: LlmClient):
        self._use_case = SummarizeJob(llm)

    def summarize(self, job: JobPosting) -> JobSummary:
        return self._use_case.summarize(job)
