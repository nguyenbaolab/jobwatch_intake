"""Layer: adapters.inbound.
Role: Show what the models cost and how long chat turns take: the /usage page and the usage
command. The page shows the current user only.
Depends on: the standard library, application, domain, FastAPI, and web_common.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Callable

from fastapi import FastAPI
from fastapi.responses import HTMLResponse

from jobwatch_intake.adapters.inbound.web_common import escape, page
from jobwatch_intake.application.usage import CostReport, ReportCosts

NOTE = (
    "Cost is tokens times the prices you set, not an invoice. A call with no price counts as 0 "
    "and is shown as unpriced. Estimated means the server sent no token counts."
)
_HEADINGS = (
    "User",
    "Month (UTC)",
    "Model",
    "Calls",
    "Cache hits",
    "Tokens in",
    "Tokens out",
    "USD",
    "Unpriced",
    "Estimated",
)


def _cells(report: CostReport) -> list[tuple[str, ...]]:
    return [
        (
            row.user_id,
            row.month,
            row.model,
            str(row.calls),
            str(row.cache_hits),
            str(row.prompt_tokens),
            str(row.completion_tokens),
            f"{row.cost_usd:.4f}",
            str(row.unpriced_calls),
            str(row.estimated_calls),
        )
        for row in report.rows
    ]


def _summary(report: CostReport) -> list[str]:
    budget = (
        "no limit is set"
        if report.budget_usd is None
        else f"budget {report.budget_usd:g} USD, "
        f"{max(0.0, report.budget_usd - report.spent_usd):.4f} USD left"
    )
    latency = (
        "no chat turn yet"
        if report.p95_seconds is None
        else f"p95 {report.p95_seconds:.3f} s over {report.turns} turn(s)"
    )
    return [
        f"{report.user_id}, {report.month}: {report.spent_usd:.4f} USD spent, {budget}.",
        f"Chat time in {report.month}: {latency}.",
    ]


def render_usage(report: CostReport) -> str:
    head = "".join(f"<th>{escape(name)}</th>" for name in _HEADINGS)
    rows = "".join(
        "<tr>"
        + "".join(
            f"<td data-label='{escape(name)}'>{escape(cell)}</td>"
            for name, cell in zip(_HEADINGS, cells)
        )
        + "</tr>"
        for cells in _cells(report)
    ) or f"<tr><td colspan={len(_HEADINGS)}>No model use recorded.</td></tr>"
    body = (
        "<h1>Model use and cost</h1>"
        + "<div class='card'>"
        + "".join(f"<p>{escape(line)}</p>" for line in _summary(report))
        + f"</div><table class='stack'><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table>"
        f"<p class='muted'>{escape(NOTE)}</p><p><a href='/'>Back to the list</a></p>"
    )
    return page("Jobwatch usage", body, current="/usage")


def format_usage(report: CostReport) -> str:
    lines = [" | ".join(_HEADINGS)]
    lines += [" | ".join(cells) for cells in _cells(report)] or ["(no model use recorded)"]
    return "\n".join([*lines, "", *_summary(report), NOTE])


def add_usage_route(app: FastAPI, report: Callable[[], CostReport]) -> None:
    @app.get("/usage", response_class=HTMLResponse)
    def usage() -> HTMLResponse:
        try:
            return HTMLResponse(render_usage(report()))
        except OSError as exc:
            return HTMLResponse(
                page("Cannot show", f"<h1>Cannot show</h1><p class='warn'>The usage files cannot be read: {escape(exc)}</p>"),
                status_code=503,
            )


def run_usage(argv: list[str], *, make_report: Callable[[Path], ReportCosts]) -> int:
    parser = argparse.ArgumentParser(
        prog="usage", description="Model cost for each user and month, and chat p95."
    )
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args(argv)
    try:
        report = make_report(args.data).execute(all_users=True)
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(format_usage(report))
    return 0
