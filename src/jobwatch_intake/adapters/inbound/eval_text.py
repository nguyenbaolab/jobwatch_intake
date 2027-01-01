"""Layer: adapters.inbound.
Role: Turn saved runs into the text of the error view, the before/after table, and the review table.
Depends on: the standard library and application.

A number that was not measured is shown as "not measured" or "n/a", never as zero.
"""

from __future__ import annotations

from jobwatch_intake.application.eval_runs import EvalRun, MatchRun, RunError

NOT_MEASURED = "not measured"


def one_line(value: object) -> str:
    """Model and posting text: one line, no control characters."""
    text = " ".join(str(value).split())
    return "".join(char if char.isprintable() else "?" for char in text)


def show_value(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, list):
        return "[" + ", ".join(one_line(item) for item in value) + "]"
    return one_line(value)


def _rate(numerator: int, denominator: int) -> str:
    if denominator == 0:
        return "n/a"
    return f"{numerator / denominator:.2f} ({numerator}/{denominator})"


def _change(before: tuple[int, int], after: tuple[int, int]) -> str:
    if before[1] == 0 or after[1] == 0:
        return "n/a"
    return f"{after[0] / after[1] - before[0] / before[1]:+.2f}"


def _described(run: EvalRun | MatchRun) -> str:
    parts = [run.meta.created_at, run.meta.source]
    if run.meta.model:
        parts.append(f"model {run.meta.model}")
    if run.meta.prompt:
        parts.append(f"prompt {run.meta.prompt}")
    if run.meta.name:
        parts.append(run.meta.name)
    return one_line(", ".join(parts))


def errors_of(run: EvalRun, field: str = "", kind: str = "") -> tuple[RunError, ...]:
    """The wrong cells of one field and/or whose kind contains a word."""
    return tuple(
        error
        for error in run.errors
        if (not field or error.field == field) and kind.lower() in error.kind.lower()
    )


def format_errors(
    run: EvalRun,
    errors: tuple[RunError, ...],
    postings: dict[str, tuple[str, str]],
) -> str:
    """Wrong cells grouped by posting. postings maps job_id to (heading, text to read)."""
    lines = [f"run: {_described(run)}", f"{len(errors)} wrong cell(s)"]
    by_job: dict[str, list[RunError]] = {}
    for error in errors:
        by_job.setdefault(error.job_id, []).append(error)
    for job_id, cells in sorted(by_job.items()):
        heading, text = postings.get(job_id, ("", ""))
        lines += ["", f"{job_id}  {one_line(heading)}".rstrip()]
        lines += [
            f"  {cell.field}: {cell.kind} | label {show_value(cell.gold)}"
            f" | prediction {show_value(cell.prediction)}"
            for cell in cells
        ]
        if text:
            lines += [
                "  | " + "".join(char if char.isprintable() else " " for char in row)
                for row in text.splitlines()
            ]
    if run.failures:
        lines += ["", "no prediction was made:"]
        lines += [f"  {one_line(job_id)}: {one_line(why)}" for job_id, why in run.failures]
    return "\n".join(lines)


def _precision(match: MatchRun | None) -> str:
    if match is None or match.expected is None:
        return NOT_MEASURED
    text = f"{match.expected:.2f}"
    if match.lowest != match.highest:
        text += f" (ties: {match.lowest:.2f} to {match.highest:.2f})"
    if match.considered < match.k:
        text += f", only {match.considered} labeled"
    return text


def _top_errors(run: EvalRun) -> str:
    top = run.top_errors()
    return "; ".join(f"{field}: {kind} ({count})" for field, kind, count in top) or "none"


def _precision_name(*matches: MatchRun | None) -> str:
    sizes = sorted({match.k for match in matches if match is not None}) or [10]
    return "precision@" + " vs @".join(str(size) for size in sizes)


def format_compare(
    before: EvalRun,
    after: EvalRun,
    match_before: MatchRun | None = None,
    match_after: MatchRun | None = None,
) -> str:
    lines = [f"before: {_described(before)}", f"after:  {_described(after)}", ""]
    if before.labels != after.labels:
        lines += [
            "WARNING: the two runs were not scored against the same labels, "
            "so the difference is not only the extractor.",
            "",
        ]
    lines += [
        "| field | before | after | change |",
        "|---|---|---|---|",
    ]
    later = {row.field: row for row in after.fields}
    for row in before.fields:
        new = later[row.field]
        old_pair, new_pair = (row.correct, row.n), (new.correct, new.n)
        lines.append(
            f"| {row.field} | {_rate(*old_pair)} | {_rate(*new_pair)} "
            f"| {_change(old_pair, new_pair)} |"
        )
        old_pair = (row.correct_nonempty, row.n_nonempty)
        new_pair = (new.correct_nonempty, new.n_nonempty)
        lines.append(
            f"| {row.field} (label not empty) | {_rate(*old_pair)} | {_rate(*new_pair)} "
            f"| {_change(old_pair, new_pair)} |"
        )
    new_skills = {row.field: row for row in after.skills}
    for row in before.skills:
        new = new_skills[row.field]
        for name, old_pair, new_pair in (
            ("precision", (row.tp, row.predicted), (new.tp, new.predicted)),
            ("recall", (row.tp, row.gold), (new.tp, new.gold)),
            ("F1", (2 * row.tp, row.predicted + row.gold), (2 * new.tp, new.predicted + new.gold)),
        ):
            lines.append(
                f"| {row.field} {name} | {_rate(*old_pair)} | {_rate(*new_pair)} "
                f"| {_change(old_pair, new_pair)} |"
            )
    change = "n/a"
    comparable = match_before and match_after and match_before.k == match_after.k
    if comparable and None not in (match_before.expected, match_after.expected):
        change = f"{match_after.expected - match_before.expected:+.2f}"
    lines.append(
        f"| {_precision_name(match_before, match_after)} | {_precision(match_before)} "
        f"| {_precision(match_after)} | {change} |"
    )
    lines += [
        "",
        f"most common errors before: {_top_errors(before)}",
        f"most common errors after: {_top_errors(after)}",
    ]
    return "\n".join(lines)


def format_review(run: EvalRun, match: MatchRun | None = None) -> str:
    """The week 4 review table: accuracy per field, precision@10, and the three commonest errors."""
    lines = [
        f"run: {_described(run)}",
        f"labeled postings: {len(run.labels)}, without a prediction: {len(run.failures)}",
        "",
        "| field | accuracy | accuracy where the label is not empty |",
        "|---|---|---|",
    ]
    lines += [
        f"| {row.field} | {_rate(row.correct, row.n)} "
        f"| {_rate(row.correct_nonempty, row.n_nonempty)} |"
        for row in run.fields
    ]
    lines += ["", "| skills | precision | recall |", "|---|---|---|"]
    lines += [
        f"| {row.field} | {_rate(row.tp, row.predicted)} | {_rate(row.tp, row.gold)} |"
        for row in run.skills
    ]
    lines += ["", f"{_precision_name(match)}: {_precision(match)}", "", "three most common errors:"]
    top = run.top_errors()
    lines += [
        f"{number}. {field}: {kind} ({count})"
        for number, (field, kind, count) in enumerate(top, start=1)
    ] or ["none"]
    return "\n".join(lines)
