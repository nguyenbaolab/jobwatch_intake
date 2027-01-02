"""Layer: adapters.inbound.
Role: One-command demo: save the fictional posting, prepare a review, serve the review screen,
the chat, and /mcp.
Depends on: the standard library, inbound draft reading, application, and domain.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path
from typing import Callable

from pydantic import ValidationError

from jobwatch_intake.adapters.inbound.draft_reader import DraftError, read_draft
from jobwatch_intake.adapters.inbound.dto import JobDraftDTO
from jobwatch_intake.application.prepare_review import PrepareReview
from jobwatch_intake.application.save_job import SaveJob
from jobwatch_intake.domain.job_posting import InvalidJobPosting, make_job_id

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765


def repo_examples_dir() -> Path:
    repo = Path(__file__).resolve().parents[4]
    candidate = repo / "examples"
    if candidate.is_dir():
        return candidate
    return Path("examples")


def prepare_demo_data(
    data_dir: Path,
    examples_dir: Path,
    make_save_job: Callable[[Path], SaveJob],
    prepare: PrepareReview,
) -> str:
    data_dir.mkdir(parents=True, exist_ok=True)
    profile_src = examples_dir / "profile.json"
    profile_dst = data_dir / "profile.json"
    if not profile_dst.exists():
        shutil.copyfile(profile_src, profile_dst)
    draft_path = examples_dir / "junior-data-engineer-helsinki.txt"
    try:
        draft = read_draft(draft_path)
        dto = JobDraftDTO.model_validate(draft)
    except (OSError, UnicodeDecodeError, DraftError, ValidationError) as exc:
        raise RuntimeError(f"demo posting could not be read: {exc}") from exc
    jobs_dir = data_dir / "jobs"
    try:
        result = make_save_job(jobs_dir).execute(dto.to_command(force=True))
    except InvalidJobPosting as exc:
        raise RuntimeError(f"demo posting is invalid: {exc}") from exc
    job_id = result.job_id or make_job_id(dto.url, dto.company, dto.title, dto.text)
    packet = prepare.execute(job_id)
    return packet.application_id


def run_demo(
    argv: list[str] | None,
    *,
    examples_dir: Path,
    make_save_job: Callable[[Path], SaveJob],
    make_prepare: Callable[[Path], PrepareReview],
    make_app: Callable[..., object],
    serve: Callable[[object, str, int], None],
) -> int:
    parser = argparse.ArgumentParser(
        description="Run the Jobwatch demo with a fake LLM, fake CV, and fake posting.",
        # --real-llm is also read before parsing, so it must be spelled in full.
        allow_abbrev=False,
    )
    parser.add_argument("--data", type=Path, default=Path("data/demo"), help="runtime directory")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="local review port")
    parser.add_argument(
        "--host",
        default=DEFAULT_HOST,
        help="bind address; only 127.0.0.1 is accepted",
    )
    parser.add_argument(
        "--prepare-only",
        action="store_true",
        help="prepare the review packet and exit without serving",
    )
    parser.add_argument(
        "--real-llm",
        action="store_true",
        help="use the OpenAI-compatible model from environment variables",
    )
    parser.add_argument(
        "--share-profile",
        action="store_true",
        help="with --real-llm, let the chat model call jobwatch_get_profile",
    )
    parser.add_argument(
        "--checkpoint",
        action="store_true",
        help="keep the chat in the PostgreSQL database of JOBWATCH_CHECKPOINT_*",
    )
    parser.add_argument(
        "--agent",
        choices=("loop", "langgraph"),
        default="loop",
        help="what runs the chat turn; langgraph needs the agents extra",
    )
    args = parser.parse_args(argv)
    if args.host != DEFAULT_HOST:
        print("The review screen binds only to 127.0.0.1.", file=sys.stderr)
        return 2
    data_dir = args.data
    try:
        application_id = prepare_demo_data(
            data_dir,
            examples_dir,
            make_save_job,
            make_prepare(data_dir),
        )
    except Exception as exc:
        print(f"Demo could not prepare the review: {exc}", file=sys.stderr)
        return 1
    print(f"Review ready for {application_id}")
    print(f"Open http://127.0.0.1:{args.port}/applications/{application_id}")
    print("The system will not submit the application. Use the review button after you apply yourself.")
    if args.prepare_only:
        return 0
    print(f"Chat: http://127.0.0.1:{args.port}/chat")
    print(f"MCP endpoint: http://127.0.0.1:{args.port}/mcp")
    extra: dict[str, object] = {"checkpoint": True} if args.checkpoint else {}
    if args.agent != "loop":
        extra["agent"] = args.agent
    try:
        app = make_app(
            data_dir, args.port, real_llm=args.real_llm, share_profile=args.share_profile, **extra
        )
    except Exception as exc:
        print(f"Demo could not start: {exc}", file=sys.stderr)
        return 1
    serve(app, DEFAULT_HOST, args.port)
    return 0


def serve_local(app: object, host: str, port: int) -> None:
    if host != DEFAULT_HOST:
        raise RuntimeError("The review screen binds only to 127.0.0.1.")
    import uvicorn

    uvicorn.run(app, host=host, port=port, log_level="info")
