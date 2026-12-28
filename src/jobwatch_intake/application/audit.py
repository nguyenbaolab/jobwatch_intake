"""Layer: application.
Role: Append-only audit rows for tracker writes. Rows never store CV, letter, or draft text.
Depends on: the standard library.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, Sequence

# Who made a write: the person at the local review screen, or a caller of an MCP tool.
LOCAL_ACTOR = "local-user"
MCP_ACTOR = "mcp-client"

STATUS_CHANGE = "status_change"
SAVE_DRAFT = "save_draft"
UPDATE_APPLICATION = "update_application"


@dataclass(frozen=True)
class AuditEntry:
    actor: str
    at: datetime
    application_id: str
    from_status: str
    to_status: str
    # Rows written before this field existed load as status changes.
    action: str = STATUS_CHANGE


class AuditLog(Protocol):
    def append(self, entry: AuditEntry) -> None:
        """Append one row. Existing rows are never rewritten."""

    def list_all(self) -> Sequence[AuditEntry]:
        """Return every stored row, oldest first."""
