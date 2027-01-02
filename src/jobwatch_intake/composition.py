"""Layer: composition.
Role: The only place that wires adapters into the use case.
Depends on: application and both adapter packages.
"""

from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, Sequence

from jobwatch_intake.adapters.inbound.chat_web import ChatScreen, add_chat_routes
from jobwatch_intake.adapters.inbound.eval_cli import RunTools
from jobwatch_intake.adapters.inbound.frameworks_eval import FrameworkTools
from jobwatch_intake.adapters.inbound.injection_eval import InjectionTools
from jobwatch_intake.adapters.inbound.mail_web import add_mail_routes
from jobwatch_intake.adapters.inbound.profile_web import add_profile_routes
from jobwatch_intake.adapters.inbound.mcp_server import create_mcp_server, mcp_lifespan, mount_mcp
from jobwatch_intake.adapters.inbound.review_app import create_review_app
from jobwatch_intake.adapters.inbound.sql_cli import SqlTools
from jobwatch_intake.adapters.inbound.tailoring_panel import Tailoring
from jobwatch_intake.adapters.inbound.task_queue import broker_settings, make_celery_app
from jobwatch_intake.adapters.inbound.usage_screen import add_usage_route
from jobwatch_intake.adapters.inbound.user_data_screen import add_data_routes
from jobwatch_intake.adapters.inbound.trajectory_cli import EvalTools
from jobwatch_intake.adapters.inbound.web_common import Sessions, sessions_for_port
from jobwatch_intake.adapters.outbound.alert_email import EmailAlertParser
from jobwatch_intake.adapters.outbound.incomplete_drafts import IncompleteDrafts
from jobwatch_intake.adapters.outbound.json_mail_stats import JsonMailStats
from jobwatch_intake.adapters.outbound.mail_sources import (
    EmlDirectorySource,
    ImapMailSource,
    load_settings,
)
from jobwatch_intake.adapters.outbound.document_readers import FileDocumentReader
from jobwatch_intake.adapters.outbound.docx_document import DocxCvRenderer, DocxLetterRenderer
from jobwatch_intake.adapters.outbound.hash_embedder import HashEmbedder
from jobwatch_intake.adapters.outbound.html_job_page import HtmlJobPageParser
from jobwatch_intake.adapters.outbound.memory_chunk_store import MemoryChunkStore
from jobwatch_intake.adapters.outbound.chat_turn_times import ChatTurnTimes
from jobwatch_intake.adapters.outbound.json_reply_cache import JsonReplyCache
from jobwatch_intake.adapters.outbound.json_usage_ledger import JsonUsageLedger
from jobwatch_intake.adapters.outbound.claude_tailor import PRICES as API_PRICES, ClaudeTailor
from jobwatch_intake.adapters.outbound.json_tailoring_repository import JsonTailoringRepository
from jobwatch_intake.adapters.outbound.pdf_document import PdfCvRenderer, PdfLetterRenderer
from jobwatch_intake.adapters.outbound.local_user_data import LocalFiles, OwnUsageRows
from jobwatch_intake.adapters.outbound.metered_chat_model import MeteredChatModel
from jobwatch_intake.adapters.outbound.pg_checkpoint_store import (
    OwnChatThreads,
    PgCheckpointStore,
    create_checkpoint_schema,
)
from jobwatch_intake.adapters.outbound.demo_chat_model import COMMANDS, DemoChatModel
from jobwatch_intake.adapters.outbound.demo_fake_llm import DemoFakeLlm, default_examples_dir
from jobwatch_intake.adapters.outbound.fake_extractors import (
    EchoGoldExtractor,
    EmptyExtractor,
    ShuffledSkillsExtractor,
)
from jobwatch_intake.adapters.outbound.fake_llm import FakeLlm
from jobwatch_intake.adapters.outbound.json_audit_log import JsonAuditLog
from jobwatch_intake.adapters.outbound.json_application_repository import JsonApplicationRepository
from jobwatch_intake.adapters.outbound.json_chat_log import JsonChatLog
from jobwatch_intake.adapters.outbound.json_draft_repository import JsonDraftRepository
from jobwatch_intake.adapters.outbound.json_eval_runs import JsonRunStore
from jobwatch_intake.adapters.outbound.json_idempotency_store import JsonIdempotencyStore
from jobwatch_intake.adapters.outbound.json_job_repository import JsonJobRepository
from jobwatch_intake.adapters.outbound.json_predictions import JsonPredictionSource
from jobwatch_intake.adapters.outbound.json_profile_repository import JsonProfileRepository
from jobwatch_intake.adapters.outbound.json_review_repository import JsonReviewRepository
from jobwatch_intake.adapters.outbound.llm_extractor import (
    USER_INSTRUCTIONS,
    LlmJobExtractor,
    parse_extraction,
)
from jobwatch_intake.adapters.outbound.llm_json import InvalidLlmReply
from jobwatch_intake.adapters.outbound.llm_summarizer import LlmJobSummarizer
from jobwatch_intake.adapters.outbound.llm_sql_writer import LlmSqlWriter, ReplaySqlWriter
from jobwatch_intake.adapters.outbound.mcp_tool_gateway import McpToolGateway
from jobwatch_intake.adapters.outbound.openai_chat_model import OpenAiChatModel
from jobwatch_intake.adapters.outbound.openai_llm import (
    OpenAiCompatibleLlm,
    llm_settings_from_env,
)
from jobwatch_intake.adapters.outbound.pg_job_database import (
    PgReadOnlyDatabase,
    UnsafeDatabaseRole,
    create_sql_schema,
    load_rows,
)
from jobwatch_intake.adapters.outbound.redacted_logging import install_log_redaction  # noqa: F401
from jobwatch_intake.adapters.outbound.replay_model import NoChatLog, ReplayModel
from jobwatch_intake.adapters.outbound.system_clock import SystemClock
from jobwatch_intake.application.api_budget import ApiBudget
from jobwatch_intake.application.audit import MCP_ACTOR
from jobwatch_intake.application.chat import (
    CHAT_TOOLS,
    PROFILE_TOOL,
    CancelToolCall,
    ConfirmToolCall,
    RunChatTurn,
    allowed_tools,
)
from jobwatch_intake.application.evaluate_extractor import ExtractorPredictions
from jobwatch_intake.application.evaluate_trajectory import RunTrajectoryCase
from jobwatch_intake.application.get_job import GetJob
from jobwatch_intake.application.chat_checkpoint import CheckpointError
from jobwatch_intake.application.reply_cache import PostingReplies
from jobwatch_intake.application.routing import RoutedExtractor, RoutedSummarizer
from jobwatch_intake.application.usage import CostMeter, MeteredLlm, ReportCosts
from jobwatch_intake.application.llm import LlmClient
from jobwatch_intake.application.import_cv import ImportCv
from jobwatch_intake.application.import_job_page import ImportJobPage
from jobwatch_intake.application.complete_job import CompleteJob
from jobwatch_intake.application.ingest_alerts import IngestAlerts, MailSource
from jobwatch_intake.application.mail_fetch import FetchJobMail, ReportMail
from jobwatch_intake.application.job_search import RankPostings
from jobwatch_intake.application.load_profile import LoadProfile
from jobwatch_intake.application.measure_matching import MeasureMatching
from jobwatch_intake.application.measure_value import MeasureValue
from jobwatch_intake.application.user_data import UserDataSource
from jobwatch_intake.application.ports import PredictionSource
from jobwatch_intake.application.prepare_review import PrepareReview
from jobwatch_intake.application.review import (
    ApproveFromReview,
    DisregardReview,
    LoadReview,
    MarkReviewShown,
)
from jobwatch_intake.application.retrieval import IndexDocument, Retrieve
from jobwatch_intake.application.save_job import SaveJob
from jobwatch_intake.application.save_letter import SaveTextDraft
from jobwatch_intake.application.search_jobs import SearchJobs
from jobwatch_intake.application.edit_profile import EditProfile
from jobwatch_intake.application.export_cv import ExportCv
from jobwatch_intake.application.export_letter import ExportLetter
from jobwatch_intake.application.match_profile import MatchJobs
from jobwatch_intake.application.tailor import LoadTailored, TailorDocuments
from jobwatch_intake.application.text_to_sql import QueryFailed
from jobwatch_intake.application.tracker import ApproveSubmit, UpdateApplication
from jobwatch_intake.domain.chunking import InvalidUser, check_user_id
from jobwatch_intake.domain.gold_label import GoldLabel
from jobwatch_intake.domain.scoring import Extraction
from jobwatch_intake.domain.usage import Prices

DEFAULT_USER = "user-local"
# Used when JOBWATCH_API_MONTHLY_BUDGET_USD is not set: API mode always has a cap.
DEFAULT_API_BUDGET_USD = 1.0


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def _amount(name: str) -> float | None:
    """A setting about money that cannot be read stops the run; it is never ignored."""
    raw = _env(name)
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        value = -1.0
    if not 0 <= value < float("inf"):
        raise ValueError(f"{name} must be a number, 0 or more")
    return value


def _prices(real: bool, small: bool = False) -> Prices | None:
    """None when a real model has no price. The fake model costs nothing."""
    prefix = "JOBWATCH_LLM_SMALL_PRICE" if small else "JOBWATCH_LLM_PRICE"
    price_in = _amount(f"{prefix}_IN_PER_MTOK")
    price_out = _amount(f"{prefix}_OUT_PER_MTOK")
    if small and price_in is None and price_out is None:
        return _prices(real)
    if price_in is None or price_out is None:
        return None if real else Prices(0.0, 0.0)
    return Prices(price_in, price_out)


def _user_id() -> str:
    try:
        return check_user_id(_env("JOBWATCH_USER_ID") or DEFAULT_USER)
    except InvalidUser as exc:
        raise ValueError(f"JOBWATCH_USER_ID: {exc}") from exc


def _shared_dir(data_dir: Path) -> Path:
    """Where the reply cache and the usage ledger live. Users of one machine may share it."""
    configured = _env("JOBWATCH_SHARED_DIR")
    return Path(configured) if configured else data_dir


def _meter(data_dir: Path) -> CostMeter:
    return CostMeter(
        JsonUsageLedger(_shared_dir(data_dir) / "usage.jsonl"),
        _user_id(),
        SystemClock(),
        _amount("JOBWATCH_MONTHLY_BUDGET_USD"),
    )


def make_report_costs(data_dir: Path) -> ReportCosts:
    return ReportCosts(
        _meter(data_dir),
        JsonUsageLedger(_shared_dir(data_dir) / "usage.jsonl"),
        ChatTurnTimes(data_dir / "chat_log.jsonl"),
        SystemClock(),
    )


def make_tailoring(data_dir: Path) -> Tailoring:
    """API mode is off unless JOBWATCH_API_MODE=on. The key is read only from the environment."""
    reviews = JsonReviewRepository(data_dir / "reviews")
    jobs = JsonJobRepository(data_dir / "jobs")
    profiles = JsonProfileRepository(data_dir / "profile.json")
    records = JsonTailoringRepository(data_dir / "tailored")
    load = LoadTailored(reviews, jobs, profiles, records).execute
    export = ExportLetter(load, PdfLetterRenderer(), SystemClock()).execute
    documents = {
        "export": export,
        "export_docx": ExportLetter(load, DocxLetterRenderer(), SystemClock()).execute,
        "cv": ExportCv(load, {"pdf": PdfCvRenderer(), "docx": DocxCvRenderer()}),
    }
    mode = _env("JOBWATCH_API_MODE").lower()
    if mode in ("", "off"):
        return Tailoring(load, None, **documents)
    if mode != "on":
        raise ValueError("JOBWATCH_API_MODE must be on or off")
    key = _env("JOBWATCH_ANTHROPIC_API_KEY")
    if not key:
        reason = "API mode is on, but JOBWATCH_ANTHROPIC_API_KEY is not set."
        return Tailoring(load, None, reason, **documents)
    cap = _amount("JOBWATCH_API_MONTHLY_BUDGET_USD")
    budget = ApiBudget(
        JsonUsageLedger(_shared_dir(data_dir) / "usage.jsonl"),
        _meter(data_dir),
        SystemClock(),
        DEFAULT_API_BUDGET_USD if cap is None else cap,
        API_PRICES,
    )
    try:
        tailor = ClaudeTailor(key, budget)
    except ImportError:
        reason = 'API mode needs the extra: pip install -e ".[api]".'
        return Tailoring(load, None, reason, **documents)
    run = TailorDocuments(
        reviews,
        jobs,
        profiles,
        JsonApplicationRepository(data_dir / "applications"),
        records,
        tailor,
        SystemClock(),
    ).execute

    def spend() -> str:
        try:
            return f"API spend this month: {budget.spent_usd():.4f} of {budget.cap_usd:g} USD."
        except OSError:
            return "API spend cannot be read, so no call will be made."

    return Tailoring(load, run, "", spend, **documents)


def make_measure_value(data_dir: Path) -> MeasureValue:
    return MeasureValue(
        JsonApplicationRepository(data_dir / "applications"),
        JsonReviewRepository(data_dir / "reviews"),
        JsonAuditLog(data_dir / "audit.jsonl"),
        SystemClock(),
    )


def _data_sources(data_dir: Path, store: PgCheckpointStore | None) -> list[UserDataSource]:
    """Stored chat goes first: if the database does not answer, no file has been removed yet."""
    chat = [] if store is None else [OwnChatThreads(store)]
    return [
        *chat,
        LocalFiles(data_dir, own_cache=not _env("JOBWATCH_SHARED_DIR")),
        OwnUsageRows(JsonUsageLedger(_shared_dir(data_dir) / "usage.jsonl"), _user_id()),
    ]


def make_user_data_sources(data_dir: Path, checkpoint: bool) -> list[UserDataSource]:
    return _data_sources(data_dir, make_checkpoint_store() if checkpoint else None)


def _small_model_llm() -> tuple[OpenAiCompatibleLlm, str] | None:
    name = _env("JOBWATCH_LLM_SMALL_MODEL")
    if not name:
        return None
    base_url, _, api_key = llm_settings_from_env()
    base_url = _env("JOBWATCH_LLM_SMALL_BASE_URL") or base_url
    return OpenAiCompatibleLlm(base_url=base_url, model=name, api_key=api_key), name


def _pipeline_steps(data_dir: Path, real: bool, examples_dir: Path | None):
    """The summarizer and the extractor, each metered, cached, and routed when a small model is set."""
    meter = _meter(data_dir)
    store = JsonReplyCache(_shared_dir(data_dir) / "llm_cache")
    cached = _env("JOBWATCH_LLM_CACHE").lower() != "off"

    def build(llm: LlmClient, model: str, prices: Prices | None):
        def parts(step: str):
            replies = PostingReplies(store, step, model, meter) if cached else None
            return MeteredLlm(llm, meter, step, model, prices), replies

        summary_llm, summary_cache = parts("summary")
        extract_llm, extract_cache = parts("extraction")
        return (
            LlmJobSummarizer(summary_llm, summary_cache),
            LlmJobExtractor(extract_llm, cache=extract_cache),
        )

    name = llm_settings_from_env()[1] if real else "fake-demo"
    summarizer, extractor = build(make_pipeline_llm(real, examples_dir), name, _prices(real))
    small = _small_model_llm() if real else None
    if small is None:
        return summarizer, extractor
    small_summarizer, small_extractor = build(small[0], small[1], _prices(real, small=True))
    return (
        RoutedSummarizer(small_summarizer, summarizer),
        RoutedExtractor(small_extractor, extractor),
    )


def make_routing_models(jobs_dir: Path) -> tuple[PredictionSource, PredictionSource]:
    """The two extractors without cache or router, for eval routing."""
    small = _small_model_llm()
    if small is None:
        raise ValueError("set JOBWATCH_LLM_SMALL_MODEL to compare two models")
    jobs = JsonJobRepository(jobs_dir)
    return (
        ExtractorPredictions(jobs, LlmJobExtractor(small[0])),
        ExtractorPredictions(jobs, LlmJobExtractor(make_llm())),
    )


def make_queue_app(data_dir: Path):
    broker, folder = broker_settings()
    return make_celery_app(broker, lambda: make_own_prepare(data_dir), folder=folder)


_CHECKPOINT_VARIABLES = (
    "JOBWATCH_CHECKPOINT_HOST",
    "JOBWATCH_CHECKPOINT_PORT",
    "JOBWATCH_CHECKPOINT_DATABASE",
)


def _checkpoint_connect(user_variable: str, password_variable: str):
    return _connect(user_variable, password_variable, _CHECKPOINT_VARIABLES)


def make_checkpoint_store() -> PgCheckpointStore:
    """Settings are checked now and the table is asked once, so a mistake stops the start."""
    _require(*_CHECKPOINT_VARIABLES, "JOBWATCH_CHECKPOINT_USER")
    store = PgCheckpointStore(
        lambda: _checkpoint_connect("JOBWATCH_CHECKPOINT_USER", "JOBWATCH_CHECKPOINT_PASSWORD"),
        _user_id(),
    )
    try:
        store.check()
    except CheckpointError as exc:
        raise DatabaseSettingsError(f"{exc}; run checkpoint-setup first") from exc
    return store


def setup_checkpoints() -> str:
    """Create the table. The application role must already exist."""
    _require(*_CHECKPOINT_VARIABLES, "JOBWATCH_CHECKPOINT_ADMIN", "JOBWATCH_CHECKPOINT_USER")
    import pg8000.exceptions

    admin = _checkpoint_connect("JOBWATCH_CHECKPOINT_ADMIN", "JOBWATCH_CHECKPOINT_ADMIN_PASSWORD")
    try:
        create_checkpoint_schema(admin, os.environ["JOBWATCH_CHECKPOINT_USER"])
    except (pg8000.exceptions.Error, ValueError) as exc:
        raise DatabaseSettingsError(f"could not set up the database: {exc}") from exc
    finally:
        admin.close()
    return "The chat_checkpoints table is ready."


def make_save_job(out_dir: Path) -> SaveJob:
    return SaveJob(JsonJobRepository(out_dir), SystemClock())


def make_import_cv(data_dir: Path) -> ImportCv:
    return ImportCv(FileDocumentReader(), JsonProfileRepository(data_dir / "profile.json"))


def make_import_job_page(out_dir: Path) -> ImportJobPage:
    return ImportJobPage(HtmlJobPageParser(), make_save_job(out_dir))


def make_ranker() -> RankPostings:
    return RankPostings(HashEmbedder())


class DatabaseSettingsError(Exception):
    """The PostgreSQL connection settings are missing, or the server cannot be reached."""


_SERVER_VARIABLES = ("JOBWATCH_SQL_HOST", "JOBWATCH_SQL_PORT", "JOBWATCH_SQL_DATABASE")


def _require(*variables: str) -> None:
    """No setting has a default: a guess could reach, and change, a server that is not ours."""
    missing = [name for name in variables if not os.environ.get(name, "").strip()]
    if missing:
        raise DatabaseSettingsError(
            f"not configured, no connection was made; set {', '.join(missing)}"
        )


def _connect(
    user_variable: str, password_variable: str, server: tuple[str, str, str] = _SERVER_VARIABLES
):
    _require(*server, user_variable)
    try:
        import pg8000.native
    except ImportError as exc:
        raise DatabaseSettingsError('install the PostgreSQL driver: pip install -e ".[postgres]"') from exc
    try:
        return pg8000.native.Connection(
            os.environ[user_variable],
            # "" and not None: the driver crashes on None when the server asks for a password.
            password=os.environ.get(password_variable, ""),
            host=os.environ[server[0]],
            port=int(os.environ[server[1]]),
            database=os.environ[server[2]],
            timeout=30,
        )
    except (pg8000.exceptions.Error, OSError, ValueError) as exc:
        raise DatabaseSettingsError(f"cannot connect to PostgreSQL: {exc}") from exc


def _load_database(jobs, applications) -> None:
    # The reader role is named here too, so it is checked before anything is opened or changed.
    _require(*_SERVER_VARIABLES, "JOBWATCH_SQL_ADMIN", "JOBWATCH_SQL_READER")
    import pg8000.exceptions

    admin = _connect("JOBWATCH_SQL_ADMIN", "JOBWATCH_SQL_ADMIN_PASSWORD")
    try:
        create_sql_schema(admin, os.environ["JOBWATCH_SQL_READER"])
        load_rows(admin, jobs, applications)
    except (pg8000.exceptions.Error, ValueError) as exc:
        raise DatabaseSettingsError(f"could not set up the database: {exc}") from exc
    finally:
        admin.close()


def _reader() -> PgReadOnlyDatabase:
    return PgReadOnlyDatabase(
        _connect("JOBWATCH_SQL_READER", "JOBWATCH_SQL_READER_PASSWORD")
    )


def make_sql_tools() -> SqlTools:
    return SqlTools(
        load=_load_database,
        make_reader=_reader,
        make_writer=lambda: LlmSqlWriter(
            MeteredLlm(
                make_llm(),
                _meter(Path("data")),
                "sql",
                llm_settings_from_env()[1],
                _prices(real=True),
            )
        ),
        make_replay=ReplaySqlWriter,
        make_jobs=make_job_repository,
        make_applications=make_application_repository,
        errors=(DatabaseSettingsError, UnsafeDatabaseRole, QueryFailed, OSError, ValueError),
    )


def make_retrieval() -> tuple[IndexDocument, Retrieve]:
    embedder, store = HashEmbedder(), MemoryChunkStore()
    return IndexDocument(embedder, store), Retrieve(embedder, store)


def make_mail_source(
    eml_dir: Path | None, env_file: Path | None, since_days: int, limit: int
) -> MailSource:
    if eml_dir is not None:
        return EmlDirectorySource(eml_dir)
    return ImapMailSource(
        load_settings(env_file),
        today=SystemClock().now().date(),
        since_days=since_days,
        limit=limit,
    )


def make_ingest_alerts(data_dir: Path) -> IngestAlerts:
    jobs_dir = data_dir / "jobs"
    return IngestAlerts(
        EmailAlertParser(),
        JsonJobRepository(jobs_dir),
        make_save_job(jobs_dir),
        IncompleteDrafts(data_dir / "mail_incomplete", jobs_dir),
    )


def make_fetch_job_mail(data_dir: Path) -> FetchJobMail:
    return FetchJobMail(make_ingest_alerts(data_dir), JsonMailStats(data_dir), SystemClock())


def make_report_mail(data_dir: Path) -> ReportMail:
    return ReportMail(JsonMailStats(data_dir), JsonJobRepository(data_dir / "jobs"))


def make_complete_job(data_dir: Path) -> CompleteJob:
    return CompleteJob(JsonJobRepository(data_dir / "jobs"))


def make_fake_predictions(kind: str, labels: Sequence[GoldLabel]) -> PredictionSource:
    if kind == "empty":
        return EmptyExtractor()
    if kind == "shuffled":
        return ShuffledSkillsExtractor(labels)
    return EchoGoldExtractor(labels)


def make_file_predictions(directory: Path) -> PredictionSource:
    return JsonPredictionSource(directory)


def make_llm_predictions(
    jobs_dir: Path, instructions: str = USER_INSTRUCTIONS
) -> PredictionSource:
    """The model extractor over saved postings. It is built without any label path."""
    extractor = LlmJobExtractor(make_llm(), instructions)
    return ExtractorPredictions(JsonJobRepository(jobs_dir), extractor)


def make_label_predictions(labels: Sequence[GoldLabel]) -> PredictionSource:
    """Gold labels used as the extraction, to measure the score formula alone."""
    return EchoGoldExtractor(labels)


def make_matching(data_dir: Path, source: PredictionSource) -> MeasureMatching:
    return MeasureMatching(
        JsonJobRepository(data_dir / "jobs"),
        JsonProfileRepository(data_dir / "profile.json"),
        source,
    )


def make_run_tools() -> RunTools:
    return RunTools(
        make_store=JsonRunStore,
        model_name=lambda: llm_settings_from_env()[1],
        default_prompt=USER_INSTRUCTIONS,
        clock=SystemClock(),
    )


def _checked_extraction(job_id: str, reply: str) -> Extraction | None:
    try:
        return parse_extraction(job_id, reply)
    except InvalidLlmReply:
        return None


CHAT_AGENTS = ("loop", "langgraph")


def _graph_agent(run: RunChatTurn, confirm=None, cancel=None):
    # Imported here: LangGraph is an optional extra.
    from jobwatch_intake.adapters.outbound.langgraph_chat import LangGraphChatAgent

    return LangGraphChatAgent(run, confirm, cancel)


def _graph_chat(model, gateway, log, clock):
    from jobwatch_intake.adapters.outbound.langgraph_chat import GraphConfirm

    agent = _graph_agent(
        RunChatTurn(model, gateway, log, clock, CHAT_TOOLS),
        ConfirmToolCall(gateway, log, clock),
        CancelToolCall(),
    )
    return agent, GraphConfirm(agent)


def make_framework_tools() -> FrameworkTools:
    def with_engine(name: str) -> EvalTools:
        tools = make_eval_tools()
        if name == "loop":
            return tools

        def runner(data_dir: Path) -> RunTrajectoryCase:
            gateway = McpToolGateway(make_mcp_server(data_dir))
            log, clock = NoChatLog(), SystemClock()
            return RunTrajectoryCase(
                gateway,
                log,
                clock,
                make_turn=lambda model: _graph_chat(model, gateway, log, clock)[0],
            )

        return replace(
            tools,
            make_runner=runner,
            injection=replace(tools.injection, make_chat=_graph_chat),
        )

    return FrameworkTools(
        base=make_eval_tools(), with_engine=with_engine, make_extractor=_replay_extractor
    )


def _completion(text: str) -> dict[str, Any]:
    return {
        "id": "fake",
        "object": "chat.completion",
        "created": 0,
        "model": "fake-replies",
        "choices": [
            {
                "index": 0,
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": text},
            }
        ],
    }


def _replay_extractor(name: str, replies: Sequence[str], sent: list[bytes]):
    """Either extractor, over a fake server that gives these replies and keeps each request."""
    left = list(replies)

    def answer(body: bytes) -> bytes:
        sent.append(body)
        return json.dumps(_completion(left.pop(0) if left else "no more replies")).encode("utf-8")

    if name == "hand-written":
        return LlmJobExtractor(
            OpenAiCompatibleLlm(post=lambda url, headers, body, timeout: answer(body))
        )
    import httpx2

    from jobwatch_intake.adapters.outbound.pydantic_ai_extractor import PydanticAiExtractor

    transport = httpx2.MockTransport(
        lambda request: httpx2.Response(
            200,
            content=answer(request.content),
            headers={"Content-Type": "application/json"},
        )
    )
    return PydanticAiExtractor(
        "http://127.0.0.1:1",
        "fake-replies",
        http_client=httpx2.AsyncClient(transport=transport),
    )


def make_eval_tools() -> EvalTools:
    """The chat eval calls the real MCP server in this process, over a temporary directory."""
    return EvalTools(
        make_save_job=make_save_job,
        make_jobs=make_job_repository,
        make_profiles=make_profile_repository,
        make_drafts=make_draft_repository,
        make_runner=lambda data_dir: RunTrajectoryCase(
            McpToolGateway(make_mcp_server(data_dir)), NoChatLog(), SystemClock()
        ),
        make_replay=ReplayModel,
        make_page_parser=HtmlJobPageParser,
        make_retrieval=make_retrieval,
        make_ranker=make_ranker,
        injection=InjectionTools(
            make_save_job=make_save_job,
            make_jobs=make_job_repository,
            make_profiles=make_profile_repository,
            make_applications=make_application_repository,
            make_gateway=lambda data_dir: McpToolGateway(make_mcp_server(data_dir)),
            make_replay=ReplayModel,
            extract=_checked_extraction,
            make_approve=lambda data_dir: ApproveSubmit(
                make_application_repository(data_dir / "applications"),
                make_idempotency_store(data_dir / "idempotency.json"),
                SystemClock(),
            ),
            clock=SystemClock(),
        ),
        make_model=lambda prompt: OpenAiChatModel.from_env()
        if prompt is None
        else OpenAiChatModel.from_env(system_prompt=prompt),
    )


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


def make_pipeline_llm(real: bool = False, examples_dir: Path | None = None) -> LlmClient:
    if real:
        return OpenAiCompatibleLlm.from_env()
    return DemoFakeLlm(examples_dir or default_examples_dir())


def make_prepare_review(
    data_dir: Path,
    *,
    real_llm: bool = False,
    examples_dir: Path | None = None,
) -> PrepareReview:
    summarizer, extractor = _pipeline_steps(data_dir, real_llm, examples_dir)
    return PrepareReview(
        jobs=JsonJobRepository(data_dir / "jobs"),
        profiles=JsonProfileRepository(data_dir / "profile.json"),
        applications=JsonApplicationRepository(data_dir / "applications"),
        drafts=JsonDraftRepository(data_dir / "drafts"),
        reviews=JsonReviewRepository(data_dir / "reviews"),
        summarizer=summarizer,
        extractor=extractor,
        clock=SystemClock(),
        audit=JsonAuditLog(data_dir / "audit.jsonl"),
    )


def make_own_prepare(data_dir: Path) -> PrepareReview:
    """The pipeline for your own posting and CV. It always calls the configured model."""
    return make_prepare_review(data_dir, real_llm=True)


def make_data_applications(data_dir: Path) -> JsonApplicationRepository:
    return JsonApplicationRepository(data_dir / "applications")


def make_review_app(
    data_dir: Path,
    lifespan: Callable[[Any], Any] | None = None,
    sessions: Sessions | None = None,
):
    reviews = JsonReviewRepository(data_dir / "reviews")
    jobs = JsonJobRepository(data_dir / "jobs")
    profiles = JsonProfileRepository(data_dir / "profile.json")
    applications = JsonApplicationRepository(data_dir / "applications")
    clock = SystemClock()
    drafts = JsonDraftRepository(data_dir / "drafts")
    load_review = LoadReview(reviews, jobs, profiles, applications, drafts)
    sessions = sessions or Sessions()
    app = create_review_app(
        load_review,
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
        tailoring=make_tailoring(data_dir),
    )
    add_usage_route(app, lambda: make_report_costs(data_dir).execute())
    # The same Sessions object as the review screen, so one CSRF token serves every form.
    add_profile_routes(
        app,
        sessions,
        load=LoadProfile(profiles),
        edit=EditProfile(profiles),
        match=MatchJobs(jobs, reviews),
    )
    return app


def make_mcp_server(data_dir: Path):
    """The five tools over the same data directory the review screen reads."""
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
    )


def add_chat(
    app,
    data_dir: Path,
    port: int,
    sessions: Sessions,
    *,
    real_llm: bool,
    share_profile: bool,
    checkpoints: PgCheckpointStore | None = None,
    agent: str = "loop",
):
    """/chat calls the tools at this server's own /mcp, like any other MCP client."""
    model = MeteredChatModel(
        OpenAiChatModel.from_env() if real_llm else DemoChatModel(),
        _meter(data_dir),
        _prices(real_llm),
    )
    gateway = McpToolGateway(f"http://127.0.0.1:{port}/mcp")
    log = JsonChatLog.from_env(data_dir / "chat_log.jsonl")
    clock = SystemClock()
    allowed = allowed_tools(real_llm, share_profile)
    screen = ChatScreen(
        model_name=model.name,
        offers_profile=PROFILE_TOOL in allowed,
        commands=() if real_llm else COMMANDS,
    )
    run = RunChatTurn(model, gateway, log, clock, allowed)
    confirm, cancel, forget = ConfirmToolCall(gateway, log, clock), CancelToolCall(), None
    if agent == "langgraph":
        from jobwatch_intake.adapters.outbound.langgraph_chat import GraphCancel, GraphConfirm

        graph = _graph_agent(run, confirm, cancel)
        run, confirm, cancel = graph, GraphConfirm(graph), GraphCancel(graph)
        forget = graph.forget
    return add_chat_routes(
        app, sessions, screen, run, confirm, cancel, checkpoints, forget
    )


def make_web_app(
    data_dir: Path,
    port: int,
    real_llm: bool = False,
    share_profile: bool = False,
    checkpoint: bool = False,
    agent: str = "loop",
):
    """The review screen, the chat, and /mcp in one process, bound to 127.0.0.1:port."""
    server = make_mcp_server(data_dir)
    sessions = sessions_for_port(port)
    app = make_review_app(data_dir, lifespan=mcp_lifespan(server), sessions=sessions)
    checkpoints = make_checkpoint_store() if checkpoint else None
    quiet = add_chat(
        app,
        data_dir,
        port,
        sessions,
        real_llm=real_llm,
        share_profile=share_profile,
        checkpoints=checkpoints,
        agent=agent,
    )
    add_data_routes(app, sessions, _data_sources(data_dir, checkpoints), quiet)
    add_mail_routes(
        app,
        sessions,
        fetch=lambda: make_fetch_job_mail(data_dir).execute(
            make_mail_source(None, None, 14, 200)
        )[1],
        report=make_report_mail(data_dir),
        complete=make_complete_job(data_dir),
    )
    mount_mcp(app, server, port)
    return app
