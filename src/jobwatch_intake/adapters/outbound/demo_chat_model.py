"""Layer: adapters.outbound.
Role: Scripted fake chat model for the demo. It turns a fixed command in the person's last message
into one tool request. It reads nothing else, so no text from a posting or a tool result can steer
it. It never opens a network connection.
Depends on: the standard library and application.
"""

from __future__ import annotations

import re
import uuid
from typing import Any, Sequence

from jobwatch_intake.application.chat import ChatMessage, ChatReply, ToolRequest, ToolSpec

COMMANDS = (
    "search <words>",
    "show <job_id>",
    "profile",
    "save draft <job_id>: <your text>",
    "set <application_id> <status>",
)

HELP = "I am a scripted fake model and only know these commands: " + "; ".join(COMMANDS) + "."
AFTER_TOOL = "The tool was called. Its own result is listed above; this sentence is from the fake model."

_PATTERNS: tuple[tuple[re.Pattern[str], str, tuple[str, ...]], ...] = tuple(
    (re.compile(pattern, re.IGNORECASE | re.DOTALL), tool, names)
    for pattern, tool, names in (
        (r"search(?:\s+(.*))?", "jobwatch_search_jobs", ("query",)),
        (r"show\s+(\S+)", "jobwatch_get_job", ("job_id",)),
        (r"profile", "jobwatch_get_profile", ()),
        (r"save\s+draft\s+([^\s:]+)\s*:\s*(.+)", "jobwatch_save_draft", ("job_id", "draft_text")),
        (r"set\s+(\S+)\s+(\S+)", "jobwatch_update_application", ("application_id", "new_status")),
    )
)


class DemoChatModel:
    name = "fake-demo"

    def reply(self, messages: Sequence[ChatMessage], tools: Sequence[ToolSpec]) -> ChatReply:
        last_user = max(index for index, item in enumerate(messages) if item.role == "user")
        if any(item.role == "tool" for item in messages[last_user + 1 :]):
            return ChatReply(AFTER_TOOL, model=self.name)
        text = messages[last_user].content.strip()
        for pattern, tool, names in _PATTERNS:
            match = pattern.fullmatch(text)
            if match is None:
                continue
            arguments: dict[str, Any] = {
                name: (value or "").strip() for name, value in zip(names, match.groups())
            }
            request = ToolRequest(f"call-{uuid.uuid4().hex[:12]}", tool, arguments)
            return ChatReply("", (request,), model=self.name)
        return ChatReply(HELP, model=self.name)
