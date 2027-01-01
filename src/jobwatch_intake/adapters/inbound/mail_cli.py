"""Layer: adapters.inbound.
Role: The fetch-mail command: arguments, the report, and the exit code.
Depends on: the standard library and application.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Callable

from jobwatch_intake.application.ingest_alerts import (
    IngestAlerts,
    MailError,
    MailOutcome,
    MailSource,
)

_STATUS = {
    "saved": "saved",
    "already_saved": "already saved",
    "look_alike": "looks like a saved posting, skipped",
    "incomplete": "NOT SAVED, missing content",
    "incomplete_kept": "NOT SAVED, draft already waiting",
}


def run_fetch_mail(
    argv: list[str] | None,
    *,
    make_source: Callable[[Path | None, Path | None, int, int], MailSource],
    make_ingest: Callable[[Path], IngestAlerts],
) -> int:
    parser = argparse.ArgumentParser(
        prog="fetch-mail",
        description="Read job-alert emails (read-only) and save the postings they list. "
        "IMAP settings come from JOBWATCH_IMAP_* in .env or the environment.",
    )
    parser.add_argument("--data", type=Path, default=Path("data"), help="directory with jobs/")
    parser.add_argument("--eml", type=Path, help="read .eml files here instead of the mailbox")
    parser.add_argument("--env-file", type=Path, help="settings file. Default: .env if present")
    parser.add_argument("--since-days", type=int, default=14, help="how far back to search")
    parser.add_argument("--limit", type=int, default=50, help="most messages to read")
    parser.add_argument("--dry-run", action="store_true", help="report only; write nothing")
    parser.add_argument(
        "--keep-look-alikes",
        action="store_true",
        help="also save a posting with the same company, title, and location as a saved one",
    )
    args = parser.parse_args(argv)
    if args.since_days < 0 or args.limit < 1:
        parser.error("--since-days must be 0 or more and --limit 1 or more")
    try:
        source = make_source(args.eml, args.env_file, args.since_days, args.limit)
        results = make_ingest(args.data).execute(
            source, dry_run=args.dry_run, keep_look_alikes=args.keep_look_alikes
        )
    except MailError as exc:
        print(f"Could not fetch mail: {_one_line(exc)}", file=sys.stderr)
        return 1
    report = format_report(results, args.dry_run)
    encoding = sys.stdout.encoding or "utf-8"
    print(report.encode(encoding, "replace").decode(encoding))
    return 0


def _one_line(value: object) -> str:
    """Email text for the terminal: one line, no control characters."""
    text = " ".join(str(value).split())
    return "".join(char if char.isprintable() else "?" for char in text)


def format_report(results: tuple[MailOutcome, ...], dry_run: bool) -> str:
    lines = ["Dry run: nothing was written."] if dry_run else []
    counts: dict[str, int] = {}
    for mail in results:
        lines.append(_one_line(mail.label))
        if mail.error:
            lines.append(f"  not read: {_one_line(mail.error)}")
            continue
        if not mail.postings:
            lines.append("  no posting recognized")
        if mail.unrecognized:
            lines.append(f"  {mail.unrecognized} block(s) with a link not recognized")
        for item in mail.postings:
            status = _STATUS[item.status]
            if dry_run and item.status == "saved":
                status = "would be saved"
            counts[status] = counts.get(status, 0) + 1
            lines.append(
                f"  {item.job_id}  {status}: {_one_line(item.title or '(no title)')}"
                f" | {_one_line(item.company or '(no company)')}"
            )
            if item.status == "look_alike":
                lines.append(f"    same as {item.detail}; --keep-look-alikes saves it")
            elif item.missing and item.status != "already_saved":
                lines.append(f"    the email does not give: {_one_line('; '.join(item.missing))}")
            if item.status.startswith("incomplete") and item.detail:
                lines.append(f"    draft: {item.detail}")
    summary = ", ".join(f"{count} {status}" for status, count in counts.items()) or "no postings"
    lines.append(f"{len(results)} message(s): {summary}")
    return "\n".join(lines)
