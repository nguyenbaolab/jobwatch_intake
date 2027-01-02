"""Layer: application.
Role: Turn a conversation, with the write waiting for Confirm, into plain data and back, so it
survives a restart.

The state holds what was said and what tools returned. It is private to one user.
Depends on: the standard library and application.chat.
"""

from __future__ import annotations

from dataclasses import asdict, replace
from typing import Any, Protocol

from jobwatch_intake.application.chat import (
    CHAT_TOOLS,
    CalledTool,
    ChatMessage,
    Conversation,
    PendingCall,
    READ_TOOLS,
    SkippedTool,
    ToolOutcome,
    ToolRequest,
    Turn,
)

FORMAT = 1
NOT_CARRIED = "[The earlier conversation was not carried over: the model settings changed.]"


class CheckpointError(Exception):
    """The conversation could not be stored or read back."""


class CheckpointStore(Protocol):
    def load(self, thread_id: str) -> dict[str, Any] | None:
        """The stored state, or None. Raise CheckpointError when it cannot be asked."""

    def save(self, thread_id: str, state: dict[str, Any]) -> None:
        """Replace the stored state. Raise CheckpointError when it is not stored."""

    def delete(self, thread_id: str) -> None:
        """Forget the thread. Raise CheckpointError when it is still stored."""


def to_state(conversation: Conversation, model: str, offers_profile: bool) -> dict[str, Any]:
    return {
        "format": FORMAT,
        "model": model,
        "offers_profile": offers_profile,
        "turns": [asdict(turn) for turn in conversation.turns],
        "history": [[asdict(message) for message in turn] for turn in conversation.history],
        "pending": None if conversation.pending is None else asdict(conversation.pending),
    }


def message_from_data(data: dict[str, Any]) -> ChatMessage:
    requests = tuple(ToolRequest(**item) for item in data["tool_requests"])
    return ChatMessage(data["role"], data["content"], requests, data["tool_call_id"])


def turn_from_data(data: dict[str, Any]) -> Turn:
    calls = [
        CalledTool(ToolOutcome(**item["outcome"]), item["confirmed"], item["answered"])
        for item in data["calls"]
    ]
    return Turn(
        id=data["id"],
        user_text=data["user_text"],
        calls=calls,
        skipped=[SkippedTool(**item) for item in data["skipped"]],
        reply=data["reply"],
        notice=data["notice"],
        stopped_reason=data["stopped_reason"],
    )


def conversation_from_data(state: dict[str, Any]) -> Conversation:
    """The plain data of to_state back into objects. from_state adds the checks of a stored one."""
    return Conversation(
        turns=[turn_from_data(item) for item in state["turns"]],
        history=[[message_from_data(item) for item in turn] for turn in state["history"]],
        pending=None if state["pending"] is None else PendingCall(**state["pending"]),
    )


def from_state(state: dict[str, Any], model: str, offers_profile: bool) -> Conversation:
    """model and offers_profile are today's settings.

    What one model was told is not sent to another, and a history made with the profile is not
    sent when the profile is now withheld. The screen and the waiting write are kept.
    """
    try:
        if state["format"] != FORMAT:
            raise CheckpointError("the stored conversation has another format")
        conversation = conversation_from_data(state)
        pending = conversation.pending
        same_boundary = state["model"] == model and (
            offers_profile or not state["offers_profile"]
        )
    except (KeyError, TypeError, AttributeError) as exc:
        raise CheckpointError("the stored conversation cannot be read") from exc
    if pending is not None and not _possible(pending, conversation):
        raise CheckpointError("the stored conversation has an impossible waiting write")
    if not same_boundary:
        conversation.history = (
            [] if pending is None else [[ChatMessage("assistant", NOT_CARRIED)]]
        )
    return conversation


def _possible(pending: PendingCall, conversation: Conversation) -> bool:
    """A write the app itself could have left waiting. Its arguments are checked at Confirm."""
    texts = (pending.id, pending.turn_id, pending.tool_call_id, pending.name)
    return (
        all(isinstance(value, str) for value in texts)
        and isinstance(pending.arguments, dict)
        and isinstance(pending.attempted, bool)
        and pending.name in CHAT_TOOLS - READ_TOOLS
        and bool(conversation.history)
        and bool(conversation.turns)
        and conversation.turns[-1].id == pending.turn_id
    )


def about_to_confirm(conversation: Conversation) -> Conversation:
    """What to store just before a confirmed write runs.

    If the app stops in the middle, the restored write says it may already be written, and its
    Confirm sends the same idempotency key.
    """
    assert conversation.pending is not None
    return replace(conversation, pending=replace(conversation.pending, attempted=True))
