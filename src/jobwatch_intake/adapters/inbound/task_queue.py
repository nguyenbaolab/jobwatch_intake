"""Layer: adapters.inbound.
Role: Prepare reviews from a Celery queue, trying again when the model server does not answer.

A message holds only a posting id. The data directory, the user, and the model settings are the
worker's own, so no posting text or profile goes to the broker.
Depends on: the standard library, application, domain, and Celery, imported when first used.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path
from typing import Any, Callable

from jobwatch_intake.application.llm import LlmUnavailable
from jobwatch_intake.application.prepare_review import PrepareReview
from jobwatch_intake.domain.job_posting import JOB_ID_PATTERN

PREPARE_TASK = "jobwatch.prepare_review"
ENV_BROKER = "JOBWATCH_CELERY_BROKER"
ENV_FOLDER = "JOBWATCH_CELERY_FOLDER"
# Seconds before each new try. First guesses.
RETRY_DELAYS = (10, 30, 90)
_log = logging.getLogger(__name__)


class QueueSettingsError(Exception):
    """The queue is not configured, or Celery is not installed."""


def broker_settings() -> tuple[str, str | None]:
    """The broker has no default: Celery's own would connect to whatever listens locally."""
    broker = os.environ.get(ENV_BROKER, "").strip()
    if not broker:
        raise QueueSettingsError(f"not configured, no connection was made; set {ENV_BROKER}")
    folder = os.environ.get(ENV_FOLDER, "").strip() or None
    if broker.startswith("filesystem:") and folder is None:
        raise QueueSettingsError(f"the filesystem broker needs {ENV_FOLDER}")
    return broker, folder


def make_celery_app(
    broker: str,
    prepare: Callable[[], PrepareReview],
    folder: str | None = None,
    delays: tuple[float, ...] = RETRY_DELAYS,
) -> Any:
    try:
        from celery import Celery
    except ImportError as exc:
        raise QueueSettingsError('install Celery: pip install -e ".[queue]"') from exc
    app = Celery("jobwatch", broker=broker, set_as_current=False)
    app.conf.update(
        task_ignore_result=True,
        task_serializer="json",
        accept_content=["json"],
        # Acknowledged after the work: a worker that dies leaves the task for another try.
        # Preparing again is safe, and a cached reply is not paid for twice.
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        broker_connection_retry_on_startup=True,
    )
    if folder is not None:
        Path(folder).mkdir(parents=True, exist_ok=True)
        app.conf.broker_transport_options = {
            "data_folder_in": folder,
            "data_folder_out": folder,
            "control_folder": str(Path(folder) / "control"),
        }

    # shared=False: otherwise every later app in this process gets this app's task.
    @app.task(name=PREPARE_TASK, bind=True, max_retries=len(delays), shared=False)
    def prepare_review(task: Any, job_id: str) -> str:
        tried = task.request.retries
        last = tried >= len(delays)
        try:
            # On the last try a missing summary is recorded in the review instead.
            packet = prepare().execute(job_id, retry_summary=not last)
        except LlmUnavailable as exc:
            if last:
                _log.error("giving up on %s after %d tries", job_id, tried + 1)
                raise
            _log.warning("the model did not answer for %s, trying again", job_id)
            raise task.retry(exc=exc, countdown=delays[tried])
        return packet.application_id

    return app


def run_queue(
    command: str, argv: list[str], *, make_app: Callable[[Path], Any]
) -> int:
    """worker: run queued tasks. enqueue: queue one posting."""
    parser = argparse.ArgumentParser(prog=command)
    parser.add_argument("--data", type=Path, default=Path("data"))
    if command == "enqueue":
        parser.add_argument("job_id")
    args = parser.parse_args(argv)
    if command == "enqueue" and JOB_ID_PATTERN.fullmatch(args.job_id) is None:
        print("job_id must match ^job-[0-9a-f]{12}$", file=sys.stderr)
        return 2
    try:
        app = make_app(args.data)
    except (QueueSettingsError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if command == "enqueue":
        app.send_task(PREPARE_TASK, args=[args.job_id])
        print(f"Queued {args.job_id}. A worker with the same data directory prepares it.")
        return 0
    # solo: one task at a time in this process, which also works on Windows.
    app.worker_main(["worker", "--pool=solo", "--loglevel=info", "--without-gossip",
                     "--without-mingle", "--without-heartbeat"])
    return 0
