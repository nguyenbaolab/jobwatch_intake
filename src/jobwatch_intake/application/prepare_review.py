"""Layer: application.
Role: Run posting -> summary -> extraction -> fit -> letter -> CV suggestions, then store a review packet.
Depends on: domain and the ports. Scoring stays a pure function.
"""

from __future__ import annotations

from jobwatch_intake.application.assess_fit import score_fit
from jobwatch_intake.application.check_claims import letter_is_approvable
from jobwatch_intake.application.draft_letter import DraftLetter
from jobwatch_intake.application.ports import (
    ApplicationRepository,
    ClaimChecker,
    Clock,
    DraftRepository,
    JobExtractor,
    JobRepository,
    JobSummarizer,
    LetterDrafter,
    ProfileRepository,
    ReviewRepository,
)
from jobwatch_intake.application.review_packet import ReviewPacket
from jobwatch_intake.application.save_letter import SaveLetter
from jobwatch_intake.application.suggest_cv import CvEditSource, SuggestCv
from jobwatch_intake.application.audit import AuditLog
from jobwatch_intake.application.tracker import JobNotFound, OpenApplication
from jobwatch_intake.domain.application import ApplicationStatus, InvalidApplication
from jobwatch_intake.domain.letter import InvalidLetter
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
        drafter: LetterDrafter,
        checker: ClaimChecker,
        advisor: CvEditSource,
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
        self._drafter = drafter
        self._checker = checker
        self._advisor = advisor
        self._clock = clock
        self._audit = audit

    def execute(self, job_id: str) -> ReviewPacket:
        job = self._jobs.get(job_id)
        if job is None:
            raise JobNotFound(f"job {job_id} does not exist")
        existing = self._applications.get_by_job(job.id)
        if existing is not None and existing.status != ApplicationStatus.draft:
            packet = self._reviews.get(existing.id)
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
        fit = score_fit(job, profile, extraction)
        drafted = DraftLetter(self._drafter, self._checker).execute(job, profile)
        if not drafted.approvable or not letter_is_approvable(drafted.letter, profile, job):
            raise InvalidLetter(
                [("letter", "the draft failed the deny-by-default claim checker")]
            )
        edits = SuggestCv(self._advisor).execute(job, profile)
        opened = OpenApplication(
            self._applications, self._jobs, self._clock, self._audit
        ).execute(job.id)
        saved = SaveLetter(self._drafts, self._clock).execute(
            job.id, opened.application_id, drafted.letter
        )
        packet = ReviewPacket(
            application_id=opened.application_id,
            job_id=job.id,
            summary=summary,
            extraction=extraction,
            fit=fit,
            letter=drafted.letter,
            cv_edits=edits,
            draft_id=saved.id,
            prepared_at=self._clock.now(),
        )
        self._reviews.save(packet)
        return packet
