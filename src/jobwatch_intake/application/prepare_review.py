"""Layer: application.
Role: Run posting -> summary -> extraction -> fit -> letter -> CV suggestions, then store a review packet.
The letter and the suggestions are assembled by code from the CV.
A failed summary or CV suggestion step is recorded in the packet and the run goes on. A failed
extraction stops the run, because nothing can be scored without the requirements.
Depends on: domain and the ports. Scoring stays a pure function.
"""

from __future__ import annotations

import logging
from dataclasses import replace

from jobwatch_intake.application.draft_letter import DraftLetter
from jobwatch_intake.application.llm import LlmError, LlmUnavailable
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
from jobwatch_intake.domain import fingerprint
from jobwatch_intake.domain.application import ApplicationStatus, InvalidApplication
from jobwatch_intake.domain.cv_advice import CvSuggestion
from jobwatch_intake.domain.evidence import verified_evidence
from jobwatch_intake.domain.fit import score_fit
from jobwatch_intake.domain.job_posting import NOT_ENOUGH_FOR_DOCUMENTS, JobPosting, Language
from jobwatch_intake.domain.profile import Profile
from jobwatch_intake.domain.scoring import Extraction
from jobwatch_intake.domain.skill_guard import keep_named_skills
from jobwatch_intake.domain.summary import InvalidSummary, JobSummary

log = logging.getLogger("prepare_review")
MAX_REASON_CHARS = 300
LEFT_OUT = (
    'The model reported "{skill}", which the posting does not name as a skill, so it is left out '
    "of the score, the letter, and the suggestions. Check the posting."
)


def _reason(exc: Exception) -> str:
    return " ".join(str(exc).split())[:MAX_REASON_CHARS] or type(exc).__name__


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

    def execute(self, job_id: str, retry_summary: bool = False) -> ReviewPacket:
        """retry_summary: a caller that will try again gets LlmUnavailable from the summary step
        instead of a review without a summary."""
        job = self._jobs.get(job_id)
        if job is None:
            raise JobNotFound(f"job {job_id} does not exist")
        if job.summary_only:
            raise InvalidApplication([("job", NOT_ENOUGH_FOR_DOCUMENTS)])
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
        summary, summary_error = self._summarize(job, retry_summary)
        extraction = self._extractor.extract(job)
        # Only quotes that are really in the posting are kept and stored.
        extraction = replace(extraction, evidence=verified_evidence(job.text, extraction.evidence))
        # A made-up skill must not reach the score or a sentence that code writes.
        extraction, dropped = keep_named_skills(
            extraction, f"{job.title}\n{job.text}", inflected=job.language == Language.fi
        )
        fit = score_fit(job, profile, extraction)
        if dropped:
            warnings = tuple(LEFT_OUT.format(skill=skill) for skill in dropped)
            fit = replace(fit, warnings=warnings + fit.warnings)
        letter = DraftLetter().execute(job, profile, extraction)
        suggestions, suggestions_error = self._suggest(profile, extraction)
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
            # Taken from the objects that were scored, so an edit made while the model ran counts.
            job_fingerprint=fingerprint.of_job(job),
            profile_fingerprint=fingerprint.of_profile(profile),
            summary_error=summary_error,
            suggestions_error=suggestions_error,
        )
        self._reviews.save(packet)
        return packet

    def _summarize(self, job: JobPosting, retry: bool) -> tuple[JobSummary | None, str]:
        try:
            return self._summarizer.summarize(job), ""
        except LlmUnavailable as exc:
            if retry:
                raise
            return None, _reason(exc)
        except (LlmError, InvalidSummary) as exc:
            return None, _reason(exc)

    def _suggest(
        self, profile: Profile, extraction: Extraction
    ) -> tuple[tuple[CvSuggestion, ...], str]:
        # Advice only, so any failure here is reported instead of losing the review.
        try:
            return SuggestCv().execute(profile, extraction), ""
        except Exception as exc:
            log.warning("CV suggestions failed", exc_info=True)
            return (), _reason(exc)
