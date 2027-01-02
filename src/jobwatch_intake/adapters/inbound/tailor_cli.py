"""Layer: adapters.inbound.
Role: The tailor command: API mode for one application from the terminal.
Depends on: the standard library, application, domain, and tailoring_panel.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Callable

from jobwatch_intake.adapters.inbound.tailoring_panel import DISCLOSURE, Tailoring, describe
from jobwatch_intake.adapters.inbound.web_common import visible
from jobwatch_intake.application.llm import LlmError
from jobwatch_intake.application.ports import UnreadableApplication, UnreadableJob, UnreadableProfile
from jobwatch_intake.application.review_packet import UnreadableReview
from jobwatch_intake.application.tailor import TailoringRefused
from jobwatch_intake.domain.profile import InvalidProfile
from jobwatch_intake.domain.tailoring import InvalidPlan


def _print(text: str) -> None:
    encoding = sys.stdout.encoding or "utf-8"
    print(visible(text).encode(encoding, "replace").decode(encoding))


def run_tailor(argv: list[str], *, make_tailoring: Callable[[Path], Tailoring]) -> int:
    parser = argparse.ArgumentParser(
        prog="tailor",
        description="With API mode on, let Claude write the letter for one application. " + DISCLOSURE,
    )
    parser.add_argument("application_id", help="app-xxxxxxxxxxxx, shown by prepare")
    parser.add_argument("--data", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        tailoring = make_tailoring(args.data)
        if tailoring.run is None:
            print(tailoring.off_reason, file=sys.stderr)
            return 1
        _print(DISCLOSURE)
        tailoring.run(args.application_id)
        view = tailoring.load(args.application_id)
    except (
        TailoringRefused,
        LlmError,
        InvalidPlan,
        InvalidProfile,
        UnreadableProfile,
        UnreadableJob,
        UnreadableReview,
        UnreadableApplication,
        OSError,
        ValueError,
    ) as exc:
        print(f"Nothing was made: {exc}", file=sys.stderr)
        return 1
    order, leads = describe(view)
    if view.written:
        _print("\nVersion: written by Claude. Check every sentence.")
    else:
        _print(
            "\nVersion: fallback, CV lines joined by code. Claude's paragraphs were not used: "
            + "; ".join(view.rejected[:3])
        )
    _print(f"\n{view.letter.body}\n\nCV section order: {order}")
    if leads:
        _print(f"Lines to lead with:\n{leads}")
    spend = tailoring.spend()
    if spend:
        _print(spend)
    return 0
