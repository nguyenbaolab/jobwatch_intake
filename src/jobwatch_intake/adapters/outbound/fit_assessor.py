"""Layer: adapters.outbound.
Role: Assess fit by extracting requirements, then scoring with the pure function.
Depends on: application.
"""

from __future__ import annotations

from jobwatch_intake.application.assess_fit import AssessFit
from jobwatch_intake.application.ports import JobExtractor
from jobwatch_intake.domain.fit import FitAssessment
from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.profile import Profile


class ExtractThenScoreAssessor:
    def __init__(self, extractor: JobExtractor):
        self._use_case = AssessFit(extractor)

    def assess(self, job: JobPosting, profile: Profile) -> FitAssessment:
        return self._use_case.assess(job, profile)
