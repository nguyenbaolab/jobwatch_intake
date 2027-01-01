"""Layer: adapters.outbound.
Role: Wrap a posting as untrusted data, and ask the model again once when its reply is invalid.
Depends on: the standard library, application, domain, and llm_json.
"""

from __future__ import annotations

import re
from typing import Callable, TypeVar

from jobwatch_intake.adapters.outbound.llm_json import InvalidLlmReply
from jobwatch_intake.application.llm import LlmClient, LlmMessage
from jobwatch_intake.application.reply_cache import PostingReplies
from jobwatch_intake.domain.job_posting import JobPosting

POSTING_START = "<<<JOB_POSTING>>>"
POSTING_END = "<<<END_JOB_POSTING>>>"
_ANGLE_RUN = re.compile(r"<{2,}|>{2,}")

RETRY_INSTRUCTIONS = (
    "That reply was rejected: {reason}. "
    "Reply again with the JSON object only, following the same instructions."
)

Parsed = TypeVar("Parsed")


def defuse(text: str) -> str:
    """Space out runs of angle brackets, so untrusted text can never spell a data marker."""
    return _ANGLE_RUN.sub(lambda run: " ".join(run.group(0)), text)


def posting_block(job: JobPosting) -> str:
    header = (
        f"title: {job.title}\n"
        f"company: {job.company}\n"
        f"location: {job.location or ''}\n"
        f"language: {job.language.value}\n"
    )
    return f"{POSTING_START}\n{defuse(header)}\n{defuse(job.text)}\n{POSTING_END}"


def ask(
    llm: LlmClient,
    system: str,
    user: str,
    parse: Callable[[str], Parsed],
    cache: PostingReplies | None = None,
) -> Parsed:
    """Return the parsed reply. An invalid reply gets one retry that says why; then it fails.

    A request that fails (no server, timeout) is not retried here. With a cache, a stored reply
    to the same request goes through the same checks as a new one, and only a reply that passed
    them is stored.
    """
    messages = (LlmMessage(role="system", content=system), LlmMessage(role="user", content=user))
    if cache is not None and (stored := cache.get(messages)) is not None:
        try:
            parsed = parse(stored)
        except InvalidLlmReply:
            pass  # Stored under older rules: ask again.
        else:
            cache.used()
            return parsed
    reply = llm.complete(messages).text
    try:
        parsed = parse(reply)
    except InvalidLlmReply as exc:
        retry = messages + (
            LlmMessage(role="assistant", content=reply),
            LlmMessage(role="user", content=RETRY_INSTRUCTIONS.format(reason=exc)),
        )
        reply = llm.complete(retry).text
        parsed = parse(reply)
    if cache is not None:
        cache.put(messages, reply)
    return parsed
