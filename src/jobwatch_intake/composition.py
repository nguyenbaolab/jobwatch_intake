"""Layer: composition.
Role: The only place that wires adapters into the use case.
Depends on: application and adapters.outbound.
"""

from __future__ import annotations

from pathlib import Path

from jobwatch_intake.adapters.outbound.echo_gold import EchoGoldExtractor
from jobwatch_intake.adapters.outbound.fake_llm import FakeLlm
from jobwatch_intake.adapters.outbound.json_application_repository import JsonApplicationRepository
from jobwatch_intake.adapters.outbound.json_draft_repository import JsonDraftRepository
from jobwatch_intake.adapters.outbound.json_idempotency_store import JsonIdempotencyStore
from jobwatch_intake.adapters.outbound.json_job_repository import JsonJobRepository
from jobwatch_intake.adapters.outbound.json_profile_repository import JsonProfileRepository
from jobwatch_intake.adapters.outbound.openai_llm import OpenAiCompatibleLlm
from jobwatch_intake.adapters.outbound.system_clock import SystemClock
from jobwatch_intake.application.save_job import SaveJob


def make_save_job(out_dir: Path) -> SaveJob:
    return SaveJob(JsonJobRepository(out_dir), SystemClock())


def make_echo_gold() -> EchoGoldExtractor:
    return EchoGoldExtractor()


def make_job_repository(out_dir: Path) -> JsonJobRepository:
    return JsonJobRepository(out_dir)


def make_profile_repository(path: Path) -> JsonProfileRepository:
    return JsonProfileRepository(path)


def make_application_repository(directory: Path) -> JsonApplicationRepository:
    return JsonApplicationRepository(directory)


def make_draft_repository(directory: Path) -> JsonDraftRepository:
    return JsonDraftRepository(directory)


def make_idempotency_store(path: Path) -> JsonIdempotencyStore:
    return JsonIdempotencyStore(path)


def make_llm() -> OpenAiCompatibleLlm:
    return OpenAiCompatibleLlm.from_env()


def make_fake_llm(reply: str = "fake completion") -> FakeLlm:
    return FakeLlm(reply)
