"""Layer: application.
Role: Run posting -> summary -> extraction -> fit -> letter -> CV suggestions, then store a review packet.
The letter and the suggestions are assembled by code from the CV.
Depends on: domain and the ports. Scoring stays a pure function.
"""

from __future__ import annotations

from dataclasses import replace

from jobwatch_intake.application.draft_letter import DraftLetter
from jobwatch_intake.application.ports import (
    ApplicationRepository,
    Clock,
    DraftRepository,
    JobExtractor,
    JobRepository,
    JobSummarizer,
    ProfileRepository,
    ReviewRepository,
)
from jobwatch_intake.application.review_packet import ReviewPacket, UnreadableReview
from jobwatch_intake.application.save_letter import SaveLetter
from jobwatch_intake.application.suggest_cv import SuggestCv
from jobwatch_intake.application.audit import AuditLog
from jobwatch_intake.application.tracker import JobNotFound, OpenApplication
from jobwatch_intake.domain.application import ApplicationStatus, InvalidApplication
from jobwatch_intake.domain.evidence import verified_evidence
from jobwatch_intake.domain.fit import score_fit
from jobwatch_intake.domain.profile import Profile


class PrepareReview:
    def __init__(
        self,
        jobs: JobRepository,
        profiles: ProfileRepository,
        applications: ApplicationRepository,
        drafts: DraftRepository,
        reviews: ReviewRepository,
        summarizer: JobSummarizer,
        extractor: JobExtractor,
        clock: Clock,
        audit: AuditLog | None = None,
    ):
        self._jobs = jobs
        self._profiles = profiles
        self._applications = applications
        self._drafts = drafts
        self._reviews = reviews
        self._summarizer = summarizer
        self._extractor = extractor
        self._clock = clock
        self._audit = audit

    def execute(self, job_id: str) -> ReviewPacket:
        job = self._jobs.get(job_id)
        if job is None:
            raise JobNotFound(f"job {job_id} does not exist")
        existing = self._applications.get_by_job(job.id)
        if existing is not None and existing.status != ApplicationStatus.draft:
            try:
                packet = self._reviews.get(existing.id)
            except UnreadableReview as exc:
                raise InvalidApplication(
                    [
                        (
                            "status",
                            f"{exc}. The application is already {existing.status.value}, "
                            "so it is left unchanged",
                        )
                    ]
                ) from exc
            if packet is None:
                raise InvalidApplication(
                    [
                        (
                            "status",
                            "a submitted application keeps its stored draft; prepare will not overwrite it",
                        )
                    ]
                )
            return packet
        profile: Profile = self._profiles.load()
        summary = self._summarizer.summarize(job)
        extraction = self._extractor.extract(job)
        # Only quotes that are really in the posting are kept and stored.
        extraction = replace(extraction, evidence=verified_evidence(job.text, extraction.evidence))
        fit = score_fit(job, profile, extraction)
        letter = DraftLetter().execute(job, profile, extraction)
        suggestions = SuggestCv().execute(profile, extraction)
        opened = OpenApplication(
            self._applications, self._jobs, self._clock, self._audit
        ).execute(job.id)
        saved = SaveLetter(self._drafts, self._clock).execute(
            job.id, opened.application_id, letter
        )
        packet = ReviewPacket(
            application_id=opened.application_id,
            job_id=job.id,
            summary=summary,
            extraction=extraction,
            fit=fit,
            letter=letter,
            cv_suggestions=suggestions,
            draft_id=saved.id,
            prepared_at=self._clock.now(),
        )
        self._reviews.save(packet)
        return packet
