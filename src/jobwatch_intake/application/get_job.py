"""Layer: application.
Role: One saved posting, with the requirements of a review prepared from that same posting.
It only reads: no model is called and nothing is written.
Depends on: domain and the ports.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from jobwatch_intake.application.ports import JobRepository, ReviewRepository
from jobwatch_intake.application.review_packet import UnreadableReview
from jobwatch_intake.application.tracker import JobNotFound
from jobwatch_intake.domain import fingerprint
from jobwatch_intake.domain.application import make_application_id
from jobwatch_intake.domain.job_posting import JOB_ID_PATTERN, JobPosting
from jobwatch_intake.domain.scoring import Extraction


class RequirementsState(str, Enum):
    current = "current"
    not_prepared = "not_prepared"
    posting_changed = "posting_changed"
    unreadable = "unreadable"


@dataclass(frozen=True)
class JobDetails:
    job: JobPosting
    # None unless state is current.
    requirements: Extraction | None
    state: RequirementsState


class GetJob:
    def __init__(self, jobs: JobRepository, reviews: ReviewRepository):
        self._jobs = jobs
        self._reviews = reviews

    def execute(self, job_id: str) -> JobDetails:
        # The pattern check keeps a made-up id from naming a file outside the job store.
        job = self._jobs.get(job_id) if JOB_ID_PATTERN.fullmatch(job_id) else None
        if job is None:
            raise JobNotFound(f"job {job_id} does not exist")
        try:
            packet = self._reviews.get(make_application_id(job.id))
        except UnreadableReview:
            return JobDetails(job, None, RequirementsState.unreadable)
        if packet is None or packet.job_id != job.id:
            return JobDetails(job, None, RequirementsState.not_prepared)
        if fingerprint.of_job(job) != packet.job_fingerprint:
            return JobDetails(job, None, RequirementsState.posting_changed)
        return JobDetails(job, packet.extraction, RequirementsState.current)
