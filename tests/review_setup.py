"""Wire a temp data directory for review and pipeline tests. Does not import composition."""

from __future__ import annotations

import shutil
from pathlib import Path

from jobwatch_intake.adapters.inbound.draft_reader import read_draft
from jobwatch_intake.adapters.inbound.dto import JobDraftDTO
from jobwatch_intake.adapters.inbound.mcp_server import (
    RateLimit,
    create_mcp_server,
    mcp_lifespan,
    mount_mcp,
)
from jobwatch_intake.adapters.inbound.review_app import create_review_app
from jobwatch_intake.adapters.outbound.demo_fake_llm import DemoFakeLlm
from jobwatch_intake.adapters.outbound.json_audit_log import JsonAuditLog
from jobwatch_intake.adapters.outbound.json_application_repository import JsonApplicationRepository
from jobwatch_intake.adapters.outbound.json_draft_repository import JsonDraftRepository
from jobwatch_intake.adapters.outbound.json_idempotency_store import JsonIdempotencyStore
from jobwatch_intake.adapters.outbound.json_job_repository import JsonJobRepository
from jobwatch_intake.adapters.outbound.json_profile_repository import JsonProfileRepository
from jobwatch_intake.adapters.outbound.json_review_repository import JsonReviewRepository
from jobwatch_intake.adapters.outbound.llm_extractor import LlmJobExtractor
from jobwatch_intake.adapters.outbound.llm_summarizer import LlmJobSummarizer
from jobwatch_intake.adapters.outbound.system_clock import SystemClock
from jobwatch_intake.application.audit import MCP_ACTOR
from jobwatch_intake.application.get_job import GetJob
from jobwatch_intake.application.load_profile import LoadProfile
from jobwatch_intake.application.prepare_review import PrepareReview
from jobwatch_intake.application.review import (
    ApproveFromReview,
    DisregardReview,
    LoadReview,
    MarkReviewShown,
)
from jobwatch_intake.application.save_job import SaveJob
from jobwatch_intake.application.save_letter import SaveTextDraft
from jobwatch_intake.application.search_jobs import SearchJobs
from jobwatch_intake.application.tracker import UpdateApplication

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
        clock=SystemClock(),
        audit=JsonAuditLog(data_dir / "audit.jsonl"),
    )


def make_app(data_dir: Path, lifespan=None, sessions=None):
    reviews = JsonReviewRepository(data_dir / "reviews")
    jobs = JsonJobRepository(data_dir / "jobs")
    profiles = JsonProfileRepository(data_dir / "profile.json")
    applications = JsonApplicationRepository(data_dir / "applications")
    clock = SystemClock()
    return create_review_app(
        LoadReview(reviews, jobs, profiles, applications, JsonDraftRepository(data_dir / "drafts")),
        MarkReviewShown(reviews, clock),
        ApproveFromReview(
            reviews,
            applications,
            JsonIdempotencyStore(data_dir / "idempotency.json"),
            clock,
            jobs=jobs,
            profiles=profiles,
            audit=JsonAuditLog(data_dir / "audit.jsonl"),
        ),
        DisregardReview(reviews, clock, applications),
        sessions=sessions,
        lifespan=lifespan,
    )


def make_server(data_dir: Path, rate_limit: RateLimit | None = None):
    """The same wiring as composition.make_mcp_server."""
    jobs = JsonJobRepository(data_dir / "jobs")
    applications = JsonApplicationRepository(data_dir / "applications")
    idempotency = JsonIdempotencyStore(data_dir / "idempotency.json")
    audit = JsonAuditLog(data_dir / "audit.jsonl")
    clock = SystemClock()
    return create_mcp_server(
        SearchJobs(jobs),
        GetJob(jobs, JsonReviewRepository(data_dir / "reviews")),
        LoadProfile(JsonProfileRepository(data_dir / "profile.json")),
        SaveTextDraft(
            jobs,
            applications,
            JsonDraftRepository(data_dir / "drafts"),
            idempotency,
            clock,
            audit,
            JsonProfileRepository(data_dir / "profile.json"),
            actor=MCP_ACTOR,
        ),
        UpdateApplication(applications, idempotency, clock, audit, actor=MCP_ACTOR),
        rate_limit=rate_limit,
    )


def make_web(data_dir: Path, port: int):
    server = make_server(data_dir)
    app = make_app(data_dir, lifespan=mcp_lifespan(server))
    mount_mcp(app, server, port)
    return app


def prepared(data_dir: Path) -> str:
    job_id = save_example_job(data_dir)
    packet = make_prepare(data_dir).execute(job_id)
    return packet.application_id
