"""Layer: adapters.inbound.
Role: The letter editor and API mode parts of the review screen, and what is said about data that
leaves the computer.
Depends on: the standard library, application, and web_common.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from jobwatch_intake.adapters.inbound.web_common import escape, visible
from jobwatch_intake.application.export_cv import ExportCv
from jobwatch_intake.application.tailor import SOURCE_API, TailoredView

SENT = (
    "the job description (title, company, full text, and the skills read from it), the skills on "
    "your profile that the posting names, and the titles and text of your CV sections"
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
    # (application_id, letter text, contact line) to a PDF. None hides the editor.
    export: Callable[[str, str, str], bytes] | None = None
    # The same letter as DOCX.
    export_docx: Callable[[str, str, str], bytes] | None = None
    # The CV arranged for the application. None hides it.
    cv: ExportCv | None = None


def describe(view: TailoredView) -> tuple[str, str]:
    """The suggested CV section order and the lines to lead with, as plain text."""
    order = ", ".join(section.title for section in view.sections)
    leads = "\n".join(
        f"{section.title}: {line}" for section in view.sections for line in section.lead_lines
    )
    return order, leads


def _which_letter(view: TailoredView) -> str:
    if view.written:
        return (
            f"<p><strong>Version: written by Claude</strong> ({escape(view.model)}) from this "
            "posting and your CV. Code checked that each sentence uses only words and numbers of "
            "the CV lines it cites. That check cannot tell whether the words are put together "
            "truthfully, so read every sentence.</p>"
        )
    if view.source == SOURCE_API:
        reasons = "".join(f"<li>{escape(visible(item))}</li>" for item in view.rejected[:3])
        return (
            "<div class='warn'><p><strong>Version: fallback, CV lines joined by code.</strong> "
            f"{escape(view.model)} chose the lines; its own paragraphs were not used:</p>"
            f"<ul>{reasons}</ul></div>"
        )
    return (
        "<p><strong>Version: CV lines joined by code.</strong> Assembled by code from the CV. No "
        "language model wrote any line of it.</p>"
    )


def render_editor(
    application_id: str, csrf_token: str, body: str, contact: str, docx: bool = False
) -> str:
    """The letter as editable text, and the buttons that turn exactly that text into a file."""
    word = (
        " <button type='submit' formaction='/applications/"
        f"{escape(application_id)}/docx'>Download as DOCX</button>"
        if docx
        else ""
    )
    return (
        f"<form class='primary' method='post' action='/applications/{escape(application_id)}/pdf'>"
        f"<input type='hidden' name='csrf_token' value='{escape(csrf_token)}'>"
        "<p><label>Contact line under your name (email, phone, city)<br>"
        f"<input name='contact' size='60' maxlength='200' value='{escape(contact)}'></label></p>"
        "<p><label>Letter text (edit it here)<br>"
        # A browser drops one newline right after the tag, so one is written for it to drop.
        f"<textarea name='body' rows='22' maxlength='6000'>\n{escape(body)}</textarea></label></p>"
        f"<button type='submit'>Download as PDF</button>{word}"
        "<p class='muted'>The file holds this text as you leave it, with your name, the date, the "
        "company and position, and your signature line. Edits are not saved: reloading the page "
        "brings back the version above. Nothing is sent to anyone.</p>"
        "</form>"
    )


def render_letter(tailoring: Tailoring, view: TailoredView, csrf_token: str) -> str:
    """The letter section of a current review."""
    return _which_letter(view) + render_editor(
        view.application_id,
        csrf_token,
        view.letter.body,
        view.profile.location,
        tailoring.export_docx is not None,
    )


def render_cv_editor(
    application_id: str, csrf_token: str, body: str, contact: str
) -> str:
    """The arranged CV as editable text, with the PDF and DOCX buttons."""
    return (
        f"<form class='primary' method='post' action='/applications/{escape(application_id)}/cv'>"
        f"<input type='hidden' name='csrf_token' value='{escape(csrf_token)}'>"
        "<p><label>Contact line under your name (email, phone, city)<br>"
        f"<input name='contact' size='60' maxlength='200' value='{escape(contact)}'></label></p>"
        "<p><label>CV text (edit it here; a line starting with ## is a heading)<br>"
        f"<textarea name='body' rows='28' maxlength='12000'>\n{escape(body)}</textarea></label></p>"
        "<button type='submit' name='format' value='pdf'>Download as PDF</button> "
        "<button type='submit' name='format' value='docx'>Download as DOCX</button>"
        "<p class='muted'>The file holds your name, the contact line, and this text as you leave "
        "it. Edits are not saved. Nothing is sent to anyone and the app never applies for you.</p>"
        "</form>"
    )


def render_panel(
    tailoring: Tailoring, view: TailoredView, csrf_token: str, can_run: bool
) -> str:
    parts = [
        "<section id='claude'><h2>Write the letter with Claude (optional)</h2>",
        f"<p>{escape(DISCLOSURE)} Claude writes the letter paragraphs from them; code checks the "
        "result against your CV.</p>",
    ]
    if view.source == SOURCE_API:
        order, leads = describe(view)
        parts.append(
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
            "<button type='submit'>Send to Claude and write the letter</button></form>"
            + (f"<p class='muted'>{escape(spend)}</p>" if spend else "")
        )
    parts.append("</section>")
    return "".join(parts)
