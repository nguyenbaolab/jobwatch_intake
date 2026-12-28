"""Layer: application.
Role: Append-only audit rows for application status changes. Rows never store CV or letter text.
Depends on: the standard library.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, Sequence


@dataclass(frozen=True)
class AuditEntry:
    actor: str
    at: datetime
    application_id: str
    from_status: str
    to_status: str


class AuditLog(Protocol):
    def append(self, entry: AuditEntry) -> None:
        """Append one status-change row. Existing rows are never rewritten."""

    def list_all(self) -> Sequence[AuditEntry]:
        """Return every stored row, oldest first."""
