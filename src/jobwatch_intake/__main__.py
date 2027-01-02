"""Layer: composition.
Role: Entry point for python -m jobwatch_intake.
Depends on: the inbound adapter and composition.
"""

from __future__ import annotations

import sys

from jobwatch_intake.adapters.inbound.cli import run, run_eval, run_labels, run_prepare
from jobwatch_intake.adapters.inbound.demo import repo_examples_dir, run_demo, serve_local
from jobwatch_intake.adapters.inbound.documents_cli import (
    run_import_cv,
    run_import_html,
    run_retrieve,
)
from jobwatch_intake.adapters.inbound.eval_cli import (
    REPORTS,
    run_eval_report,
    run_fit_labels,
    run_match,
)
from jobwatch_intake.adapters.inbound.frameworks_eval import run_frameworks_eval
from jobwatch_intake.adapters.inbound.mail_cli import (
    run_complete_job,
    run_fetch_mail,
    run_mail_stats,
)
from jobwatch_intake.adapters.inbound.routing_eval import run_routing_eval
from jobwatch_intake.adapters.inbound.tailor_cli import run_tailor
from jobwatch_intake.adapters.inbound.task_queue import run_queue
from jobwatch_intake.adapters.inbound.usage_screen import run_usage
from jobwatch_intake.adapters.inbound.user_data_screen import run_delete_data, run_export_data
from jobwatch_intake.adapters.inbound.value_cli import run_value
from jobwatch_intake.adapters.inbound.search_cli import run_find_jobs, run_search_eval
from jobwatch_intake.adapters.inbound.sql_cli import run_ask, run_sql_eval, run_sql_load
from jobwatch_intake.adapters.inbound.trajectory_cli import COMMANDS, run_trajectory_eval
from jobwatch_intake.composition import (
    install_log_redaction,
    make_data_applications,
    make_draft_repository,
    make_import_cv,
    make_import_job_page,
    make_profile_repository,
    make_retrieval,
    make_eval_tools,
    make_framework_tools,
    make_job_repository,
    make_label_predictions,
    make_matching,
    make_run_tools,
    make_fake_predictions,
    make_file_predictions,
    make_complete_job,
    make_fetch_job_mail,
    make_report_mail,
    make_llm_predictions,
    make_mail_source,
    make_own_prepare,
    make_prepare_review,
    make_save_job,
    make_ranker,
    make_sql_tools,
    make_tailoring,
    make_web_app,
    make_queue_app,
    make_report_costs,
    make_routing_models,
    make_measure_value,
    make_user_data_sources,
    setup_checkpoints,
)


def main(argv: list[str] | None = None) -> int:
    install_log_redaction()
    args = sys.argv[1:] if argv is None else argv
    if args[:1] == ["eval"] and args[1:2] and args[1] in REPORTS:
        return run_eval_report(args[1:], tools=make_run_tools(), make_jobs=make_job_repository)
    if args[:1] == ["eval"] and args[1:2] and args[1] in COMMANDS:
        return run_trajectory_eval(args[1:], tools=make_eval_tools())
    if args[:2] == ["eval", "frameworks"]:
        return run_frameworks_eval(args[2:], tools=make_framework_tools())
    if args[:2] == ["eval", "routing"]:
        return run_routing_eval(
            args[2:],
            make_jobs=make_job_repository,
            make_from_files=make_file_predictions,
            make_from_models=make_routing_models,
            make_fake=make_fake_predictions,
        )
    if args[:2] == ["eval", "search"]:
        return run_search_eval(
            args[2:],
            make_ranker=make_ranker,
            make_jobs=make_job_repository,
            make_profiles=make_profile_repository,
        )
    if args[:2] == ["eval", "sql"]:
        return run_sql_eval(args[2:], tools=make_sql_tools())
    if args[:1] == ["find-jobs"]:
        return run_find_jobs(
            args[1:],
            make_ranker=make_ranker,
            make_jobs=make_job_repository,
            make_profiles=make_profile_repository,
        )
    if args[:1] == ["sql-load"]:
        return run_sql_load(args[1:], tools=make_sql_tools())
    if args[:1] == ["ask"]:
        return run_ask(args[1:], tools=make_sql_tools())
    if args[:1] == ["match"]:
        return run_match(
            args[1:],
            tools=make_run_tools(),
            make_matching=make_matching,
            make_from_files=make_file_predictions,
            make_from_llm=make_llm_predictions,
            make_from_labels=make_label_predictions,
        )
    if args[:1] == ["fit-labels"]:
        return run_fit_labels(args[1:], make_jobs=make_job_repository)
    if args[:1] == ["eval"]:
        return run_eval(
            args[1:],
            make_fake=make_fake_predictions,
            make_from_files=make_file_predictions,
            make_from_llm=make_llm_predictions,
            tools=make_run_tools(),
        )
    if args[:1] == ["import-cv"]:
        return run_import_cv(args[1:], make_import=make_import_cv)
    if args[:1] == ["import-html"]:
        return run_import_html(args[1:], make_import=make_import_job_page)
    if args[:1] == ["retrieve"]:
        return run_retrieve(
            args[1:],
            make_tools=make_retrieval,
            make_profiles=make_profile_repository,
            make_drafts=make_draft_repository,
        )
    if args[:1] == ["fetch-mail"]:
        return run_fetch_mail(
            args[1:], make_source=make_mail_source, make_fetch=make_fetch_job_mail
        )
    if args[:1] == ["mail-stats"]:
        return run_mail_stats(args[1:], make_report=make_report_mail)
    if args[:1] == ["complete-job"]:
        return run_complete_job(args[1:], make_complete=make_complete_job)
    if args[:1] == ["labels"]:
        return run_labels(args[1:], make_job_repository)
    if args[:1] == ["demo"]:
        real = "--real-llm" in args
        examples = repo_examples_dir()
        return run_demo(
            args[1:],
            examples_dir=examples,
            make_save_job=make_save_job,
            make_prepare=lambda data_dir: make_prepare_review(
                data_dir, real_llm=real, examples_dir=examples
            ),
            make_app=make_web_app,
            serve=serve_local,
        )
    if args[:1] == ["prepare"]:
        return run_prepare(
            args[1:],
            make_prepare=make_own_prepare,
            make_applications=make_data_applications,
        )
    if args[:1] == ["tailor"]:
        return run_tailor(args[1:], make_tailoring=make_tailoring)
    if args[:1] == ["review"]:
        return _run_review(args[1:])
    if args[:1] == ["usage"]:
        return run_usage(args[1:], make_report=make_report_costs)
    if args[:1] == ["value"]:
        return run_value(args[1:], make_measure=make_measure_value)
    if args[:1] == ["export-data"]:
        return run_export_data(args[1:], make_sources=make_user_data_sources)
    if args[:1] == ["delete-data"]:
        return run_delete_data(args[1:], make_sources=make_user_data_sources)
    if args[:1] in (["worker"], ["enqueue"]):
        return run_queue(args[0], args[1:], make_app=make_queue_app)
    if args == ["checkpoint-setup"]:
        return _run_checkpoint_setup()
    return run(args, make_save_job)


def _run_review(argv: list[str]) -> int:
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description="Serve the local review screen.")
    parser.add_argument("--data", type=Path, default=Path("data/demo"))
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument(
        "--real-llm",
        action="store_true",
        help="let the chat use the OpenAI-compatible model from environment variables",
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
    parsed = parser.parse_args(argv)
    if parsed.host != "127.0.0.1":
        print("The review screen binds only to 127.0.0.1.", file=sys.stderr)
        return 2
    try:
        app = make_web_app(
            parsed.data,
            parsed.port,
            real_llm=parsed.real_llm,
            share_profile=parsed.share_profile,
            checkpoint=parsed.checkpoint,
            agent=parsed.agent,
        )
    except Exception as exc:
        print(f"Could not start: {exc}", file=sys.stderr)
        return 1
    serve_local(app, "127.0.0.1", parsed.port)
    return 0


def _run_checkpoint_setup() -> int:
    try:
        print(setup_checkpoints())
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
