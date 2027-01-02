"""Layer: application.
Role: For each saved posting, which of the skills and languages it asks for the profile has.
Depends on: domain and the ports. Nothing is scored here and no model is called.
"""

from __future__ import annotations

from dataclasses import dataclass

from jobwatch_intake.application.ports import JobRepository, ReviewRepository
from jobwatch_intake.domain import fingerprint
from jobwatch_intake.domain.gold_label import Requirement
from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.letter import find_skill
from jobwatch_intake.domain.profile import Profile
from jobwatch_intake.domain.scoring import Extraction
from jobwatch_intake.domain.skill_guard import match_skills, named_skills

FROM_REVIEW = "requirements read for the review"
FROM_ALERT = "skills shown in the job alert"
FROM_WORDS = "word search in the posting (it can miss skills)"


@dataclass(frozen=True)
class JobMatch:
    job: JobPosting
    matched: tuple[str, ...]
    missing: tuple[str, ...]
    source: str
    # Required languages the profile does not list. Known only from a review.
    missing_languages: tuple[str, ...] = ()


class MatchJobs:
    def __init__(self, jobs: JobRepository, reviews: ReviewRepository):
        self._jobs = jobs
        self._reviews = reviews

    def execute(self, profile: Profile) -> tuple[JobMatch, ...]:
        read: dict[str, tuple[str, Extraction]] = {
            packet.job_id: (packet.job_fingerprint, packet.extraction)
            for packet in self._reviews.list_all()
        }
        return tuple(self._match(job, profile, read.get(job.id)) for job in self._jobs.list_all())

    def _match(
        self, job: JobPosting, profile: Profile, review: tuple[str, Extraction] | None
    ) -> JobMatch:
        languages: tuple[str, ...] = ()
        if review is not None and review[0] == fingerprint.of_job(job):
            extraction = review[1]
            wanted = (*extraction.skills_required, *extraction.skills_preferred)
            source = FROM_REVIEW
            spoken = {item.name.strip().lower() for item in profile.languages}
            languages = tuple(
                name
                for name in ("finnish", "swedish", "english")
                if getattr(extraction, name).requirement == Requirement.required
                and name not in spoken
            )
        elif job.summary_only and job.skills:
            wanted, source = job.skills, FROM_ALERT
        else:
            text = f"{job.title}\n{job.text}"
            listed = tuple(s for s in profile.skills if find_skill(s, text) is not None)
            wanted, source = (*job.skills, *named_skills(text), *listed), FROM_WORDS
        matched, missing = match_skills(wanted, profile.skills)
        return JobMatch(job, matched, missing, source, languages)
