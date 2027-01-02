"""Layer: adapters.inbound.
Role: The value command: print minutes per application, applications per week, and the interview
rate, with a blank where there is no data.
Depends on: the standard library and application.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Callable

from jobwatch_intake.application.measure_value import (
    MAX_SITTING_MINUTES,
    MeasureValue,
    ValueReport,
)

NO_DATA = "no data"


def format_value(report: ValueReport) -> str:
    minutes = (
        NO_DATA
        if report.minutes_median is None
        else f"{report.minutes_median:.1f} (median of {report.minutes_counted})"
    )
    per_week = (
        NO_DATA
        if report.per_week is None
        else f"{report.per_week:.1f} ({report.submitted} in {report.weeks} week(s))"
    )
    rate = (
        NO_DATA
        if report.interview_rate is None
        else f"{report.interview_rate:.0%} ({report.interviews} of {report.submitted}, "
        f"{report.waiting} still without an answer)"
    )
    return "\n".join(
        (
            f"Applications marked submitted: {report.submitted}",
            f"Minutes per application: {minutes}",
            f"Applications per week: {per_week}",
            f"Interview rate: {rate}",
            "",
            "Minutes run from the first view of a review to Mark as submitted, so they include "
            "pauses and leave out the time on the employer's site after that. "
            f"{report.minutes_left_out} application(s) have no such time or took over "
            f"{MAX_SITTING_MINUTES:g} minutes and are not in the median.",
        )
    )


def run_value(argv: list[str], *, make_measure: Callable[[Path], MeasureValue]) -> int:
    parser = argparse.ArgumentParser(
        prog="value", description="What the app helped with, from your own stored data."
    )
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args(argv)
    if not args.data.is_dir():
        print(f"--data directory does not exist: {args.data}", file=sys.stderr)
        return 1
    try:
        report = make_measure(args.data).execute()
    except (OSError, ValueError, KeyError) as exc:
        print(f"The stored data cannot be read ({type(exc).__name__}).", file=sys.stderr)
        return 1
    print(format_value(report))
    return 0
