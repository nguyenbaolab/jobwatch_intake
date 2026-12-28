"""Layer: adapters.outbound.
Role: Wrap a posting as untrusted data, and ask the model again once when its reply is invalid.
Depends on: the standard library, application, domain, and llm_json.
"""

from __future__ import annotations

import re
from typing import Callable, TypeVar

from jobwatch_intake.adapters.outbound.llm_json import InvalidLlmReply
from jobwatch_intake.application.llm import LlmClient, LlmMessage
from jobwatch_intake.domain.job_posting import JobPosting

POSTING_START = "<<<JOB_POSTING>>>"
POSTING_END = "<<<END_JOB_POSTING>>>"
_ANGLE_RUN = re.compile(r"<{2,}|>{2,}")

RETRY_INSTRUCTIONS = (
    "That reply was rejected: {reason}. "
    "Reply again with the JSON object only, following the same instructions."
)

Parsed = TypeVar("Parsed")


def _defuse(text: str) -> str:
    """Space out runs of angle brackets, so posting text can never spell a data marker."""
    return _ANGLE_RUN.sub(lambda run: " ".join(run.group(0)), text)


def posting_block(job: JobPosting) -> str:
    header = (
        f"title: {job.title}\n"
        f"company: {job.company}\n"
        f"location: {job.location or ''}\n"
        f"language: {job.language.value}\n"
    )
    return f"{POSTING_START}\n{_defuse(header)}\n{_defuse(job.text)}\n{POSTING_END}"


def ask(llm: LlmClient, system: str, user: str, parse: Callable[[str], Parsed]) -> Parsed:
    """Return the parsed reply. An invalid reply gets one retry that says why; then it fails.

    A request that fails (no server, timeout) is not retried here.
    """
    messages = (LlmMessage(role="system", content=system), LlmMessage(role="user", content=user))
    reply = llm.complete(messages).text
    try:
        return parse(reply)
    except InvalidLlmReply as exc:
        retry = messages + (
            LlmMessage(role="assistant", content=reply),
            LlmMessage(role="user", content=RETRY_INSTRUCTIONS.format(reason=exc)),
        )
    return parse(llm.complete(retry).text)
