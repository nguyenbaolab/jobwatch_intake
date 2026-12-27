"""Wire a temp data directory for review and pipeline tests. Does not import composition."""

from __future__ import annotations

import shutil
from pathlib import Path

from jobwatch_intake.adapters.inbound.draft_reader import read_draft
from jobwatch_intake.adapters.inbound.dto import JobDraftDTO
from jobwatch_intake.adapters.inbound.review_app import create_review_app
from jobwatch_intake.adapters.outbound.demo_fake_llm import DemoFakeLlm
from jobwatch_intake.adapters.outbound.json_audit_log import JsonAuditLog
from jobwatch_intake.adapters.outbound.json_application_repository import JsonApplicationRepository
from jobwatch_intake.adapters.outbound.json_draft_repository import JsonDraftRepository
from jobwatch_intake.adapters.outbound.json_idempotency_store import JsonIdempotencyStore
from jobwatch_intake.adapters.outbound.json_job_repository import JsonJobRepository
from jobwatch_intake.adapters.outbound.json_profile_repository import JsonProfileRepository
from jobwatch_intake.adapters.outbound.json_review_repository import JsonReviewRepository
from jobwatch_intake.adapters.outbound.llm_cv_advisor import LlmCvAdvisor
from jobwatch_intake.adapters.outbound.llm_extractor import LlmJobExtractor
from jobwatch_intake.adapters.outbound.llm_letter_drafter import LlmLetterDrafter
from jobwatch_intake.adapters.outbound.llm_summarizer import LlmJobSummarizer
from jobwatch_intake.adapters.outbound.system_clock import SystemClock
from jobwatch_intake.application.check_claims import StrictClaimChecker
from jobwatch_intake.application.prepare_review import PrepareReview
from jobwatch_intake.application.review import (
    ApproveFromReview,
    DisregardReview,
    LoadReview,
    MarkReviewShown,
)
from jobwatch_intake.application.save_job import SaveJob

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


def save_example_job(data_dir: Path, draft_name: str = "junior-data-engineer-helsinki.txt") -> str:
    data_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(EXAMPLES / "profile.json", data_dir / "profile.json")
    draft = read_draft(EXAMPLES / draft_name)
    dto = JobDraftDTO.model_validate(draft)
    result = SaveJob(JsonJobRepository(data_dir / "jobs"), SystemClock()).execute(
        dto.to_command(force=True)
    )
    return result.job_id


def make_prepare(data_dir: Path, llm: DemoFakeLlm | None = None) -> PrepareReview:
    client = llm or DemoFakeLlm(EXAMPLES)
    return PrepareReview(
        jobs=JsonJobRepository(data_dir / "jobs"),
        profiles=JsonProfileRepository(data_dir / "profile.json"),
        applications=JsonApplicationRepository(data_dir / "applications"),
        drafts=JsonDraftRepository(data_dir / "drafts"),
        reviews=JsonReviewRepository(data_dir / "reviews"),
        summarizer=LlmJobSummarizer(client),
        extractor=LlmJobExtractor(client),
        drafter=LlmLetterDrafter(client),
        checker=StrictClaimChecker(),
        advisor=LlmCvAdvisor(client),
        clock=SystemClock(),
        audit=JsonAuditLog(data_dir / "audit.jsonl"),
    )


def make_app(data_dir: Path):
    reviews = JsonReviewRepository(data_dir / "reviews")
    jobs = JsonJobRepository(data_dir / "jobs")
    profiles = JsonProfileRepository(data_dir / "profile.json")
    applications = JsonApplicationRepository(data_dir / "applications")
    clock = SystemClock()
    return create_review_app(
        LoadReview(reviews, jobs, profiles, applications),
        MarkReviewShown(reviews, clock),
        ApproveFromReview(
            reviews,
            applications,
            JsonIdempotencyStore(data_dir / "idempotency.json"),
            clock,
            jobs=jobs,
            profiles=profiles,
            checker=StrictClaimChecker(),
            audit=JsonAuditLog(data_dir / "audit.jsonl"),
        ),
        DisregardReview(reviews, clock, applications),
    )


def prepared(data_dir: Path) -> str:
    job_id = save_example_job(data_dir)
    packet = make_prepare(data_dir).execute(job_id)
    return packet.application_id
