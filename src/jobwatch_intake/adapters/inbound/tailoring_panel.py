"""Layer: adapters.inbound.
Role: The API mode part of the review screen, and what is said about data that leaves the computer.
Depends on: the standard library, application, and web_common.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from jobwatch_intake.adapters.inbound.web_common import escape, visible
from jobwatch_intake.application.tailor import SOURCE_API, TailoredView

SENT = (
    "the posting (title, company, full text, and the skills read from it), the skills on your "
    "profile that the posting names, and the titles and text of your CV sections"
)
NOT_SENT = (
    "your profile's name, location, languages, and years fields, your applications, your chat, "
    "and any other file"
)
DISCLOSURE = (
    f"Sent to Anthropic's API (api.anthropic.com) when you ask: {SENT}. Emails, phone numbers, "
    "and id numbers that match a pattern are masked; a name or address written inside a CV "
    f"section is sent as it is. Not sent: {NOT_SENT}. The CV is personal data, handled under "
    "Anthropic's terms once it leaves your computer."
)
HOW_TO_ENABLE = (
    "API mode is off. To turn it on, set JOBWATCH_API_MODE=on and JOBWATCH_ANTHROPIC_API_KEY in "
    "your environment, install the extra with pip install -e \".[api]\", and restart."
)


@dataclass(frozen=True)
class Tailoring:
    """How the screen reaches API mode. run is None while the mode is off or not ready."""

    load: Callable[[str], TailoredView]
    run: Callable[[str], object] | None
    # Why run is None, as a sentence.
    off_reason: str = HOW_TO_ENABLE
    # "0.0012 of 1 USD used this month", or "".
    spend: Callable[[], str] = lambda: ""


def describe(view: TailoredView) -> tuple[str, str]:
    """The suggested CV section order and the lines to lead with, as plain text."""
    order = ", ".join(section.title for section in view.sections)
    leads = "\n".join(
        f"{section.title}: {line}" for section in view.sections for line in section.lead_lines
    )
    return order, leads


def render_panel(
    tailoring: Tailoring, view: TailoredView, csrf_token: str, can_run: bool
) -> str:
    parts = [
        "<section id='claude'><h2>Letter and CV advice with Claude (optional)</h2>",
        f"<p>{escape(DISCLOSURE)}</p>",
    ]
    if view.source == SOURCE_API:
        order, leads = describe(view)
        parts.append(
            f"<p class='muted'>{escape(view.model)} chose which of your CV lines to use and in what "
            "order. Code copied them word for word; the model wrote none of this text. A line "
            "taken without its neighbours can read differently, so check each one.</p>"
            f"<pre>{escape(visible(view.letter.body))}</pre>"
            f"<h3>Suggested CV section order</h3><p>{escape(order)}</p>"
        )
        if leads:
            parts.append(f"<h3>Lines to lead with</h3><pre>{escape(visible(leads))}</pre>")
    elif view.api_result_ignored:
        parts.append("<p class='warn'>An earlier API result no longer fits and is not shown.</p>")
    if tailoring.run is None:
        parts.append(f"<p class='muted'>{escape(tailoring.off_reason)}</p>")
    elif can_run:
        spend = tailoring.spend()
        parts.append(
            "<form method='post' action='/applications/"
            f"{escape(view.application_id)}/tailor'>"
            f"<input type='hidden' name='csrf_token' value='{escape(csrf_token)}'>"
            "<button type='submit'>Send to Claude and choose</button></form>"
            + (f"<p class='muted'>{escape(spend)}</p>" if spend else "")
        )
    parts.append("</section>")
    return "".join(parts)
