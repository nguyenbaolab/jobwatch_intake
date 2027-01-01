"""Layer: application.
Role: Send each posting to the small or the large model, and move to the large one when the small
model's reply cannot be used.
Depends on: application and domain.
"""

from __future__ import annotations

from jobwatch_intake.application.llm import InvalidReply
from jobwatch_intake.application.ports import JobExtractor, JobSummarizer
from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.routing import SMALL, extraction_tier, summary_tier
from jobwatch_intake.domain.scoring import Extraction
from jobwatch_intake.domain.summary import InvalidSummary, JobSummary


class RoutedExtractor:
    def __init__(self, small: JobExtractor, large: JobExtractor):
        self._small = small
        self._large = large

    def extract(self, job: JobPosting) -> Extraction:
        if extraction_tier(job) == SMALL:
            try:
                return self._small.extract(job)
            except InvalidReply:
                pass
        return self._large.extract(job)


class RoutedSummarizer:
    def __init__(self, small: JobSummarizer, large: JobSummarizer):
        self._small = small
        self._large = large

    def summarize(self, job: JobPosting) -> JobSummary:
        if summary_tier(job) == SMALL:
            try:
                return self._small.summarize(job)
            except (InvalidReply, InvalidSummary):
                pass
        return self._large.summarize(job)
