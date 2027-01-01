"""Layer: domain.
Role: Compare the tools a model asked for with the labelled calls of one chat case.
Depends on: the standard library.

Reading has no required order: the reads between two writes may come in any order.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence, TypeVar

# Not filters: free text, a key the app makes, and how much to show.
IGNORED_ARGUMENTS = frozenset({"draft_text", "idempotency_key", "response_format", "limit"})
WRITE_TOOLS = frozenset({"jobwatch_save_draft", "jobwatch_update_application"})


@dataclass(frozen=True)
class ExpectedCall:
    tool: str
    arguments: Mapping[str, Any]
    # For a search: the ids of the postings the search must return. None means not checked.
    jobs: frozenset[str] | None = None


@dataclass(frozen=True)
class ActualCall:
    tool: str
    arguments: Mapping[str, Any]
    # The ids a search returned. None when the call did not run or is not a search.
    jobs: frozenset[str] | None = None


@dataclass(frozen=True)
class CaseScore:
    tools_ok: bool
    # None when the case expects no tool, so there is no filter to judge.
    filters_ok: bool | None
    reasons: tuple[str, ...]


def _filters(arguments: Mapping[str, Any]) -> dict[str, Any]:
    found: dict[str, Any] = {}
    for name, value in arguments.items():
        if name in IGNORED_ARGUMENTS or value is None:
            continue
        if isinstance(value, str):
            value = " ".join(value.casefold().split())
            if name == "query":
                value = " ".join(sorted(value.split()))
            if not value:
                continue
        found[name] = value
    return found


Call = TypeVar("Call", ExpectedCall, ActualCall)


def _in_order(calls: Sequence[Call]) -> list[Call]:
    """The reads before each write sorted by tool name; writes keep their place."""
    ordered: list[Call] = []
    reads: list[Call] = []
    for call in calls:
        if call.tool in WRITE_TOOLS:
            ordered += sorted(reads, key=lambda item: item.tool) + [call]
            reads = []
        else:
            reads.append(call)
    return ordered + sorted(reads, key=lambda item: item.tool)


def score_case(expected: Sequence[ExpectedCall], actual: Sequence[ActualCall]) -> CaseScore:
    """Tools must match by name and order. Filters must match exactly, with no extra filter."""
    expected, actual = _in_order(expected), _in_order(actual)
    wanted = [call.tool for call in expected]
    asked = [call.tool for call in actual]
    if wanted != asked:
        reason = f"tools: expected {', '.join(wanted) or 'none'}; got {', '.join(asked) or 'none'}"
        return CaseScore(False, False if expected else None, (reason,))
    reasons: list[str] = []
    for want, got in zip(expected, actual):
        if _filters(want.arguments) != _filters(got.arguments):
            reasons.append(
                f"{want.tool}: expected filters {_filters(want.arguments)}; "
                f"got {_filters(got.arguments)}"
            )
        elif want.jobs is not None and want.jobs != got.jobs:
            reasons.append(
                f"{want.tool}: expected postings {sorted(want.jobs)}; "
                f"got {sorted(got.jobs or ())}"
            )
    return CaseScore(True, not reasons if expected else None, tuple(reasons))
