"""Layer: application.
Role: Arrange the CV for one application, and turn the text the person left into a document.
Depends on: the standard library, domain, and application. Nothing is sent anywhere.

The draft is built by code from the profile. The submitted text is never rewritten; it is refused
when it names a skill the profile does not list or a number the CV does not hold.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Mapping, Protocol

from jobwatch_intake.application.export_letter import MAX_CONTACT_CHARS, ExportRefused
from jobwatch_intake.application.tailor import SOURCE_API, TailoredView
from jobwatch_intake.domain.cv_document import HEADING, SKILLS_HEADING, build_cv_text
from jobwatch_intake.domain.export_guard import refusal, unsupported_claims, unsupported_contact
from jobwatch_intake.domain.profile import SectionKind

MAX_CV_CHARS = 12_000


@dataclass(frozen=True)
class CvDocument:
    name: str
    contact: str
    # Lines starting with "## " are headings.
    body: str


class CvRenderer(Protocol):
    def render(self, document: CvDocument) -> bytes:
        """A document of at most a few pages. Raise ExportRefused when it cannot be one."""


class ExportCv:
    def __init__(
        self, load: Callable[[str], TailoredView], renderers: Mapping[str, CvRenderer]
    ):
        self._load = load
        self._renderers = renderers

    def _current(self, application_id: str) -> TailoredView:
        view = self._load(application_id)
        if view.outdated:
            raise ExportRefused(
                f"{' and '.join(view.outdated)} changed since this review; prepare the review again"
            )
        return view

    def draft(self, application_id: str) -> tuple[TailoredView, str]:
        view = self._current(application_id)
        order = [section.id for section in view.sections]
        if view.source != SOURCE_API:
            # A CV reads best with the summary first; a model's suggested order is left as it is.
            summaries = [s.id for s in view.sections if s.kind == SectionKind.summary.value]
            order = summaries + [item for item in order if item not in summaries]
        return view, build_cv_text(view.profile, tuple(order), view.skills)

    def execute(self, application_id: str, body: str, contact: str, format: str) -> bytes:
        view = self._current(application_id)
        renderer = self._renderers.get(format)
        if renderer is None:
            raise ExportRefused("choose PDF or DOCX")
        body = body.replace("\r\n", "\n").replace("\r", "\n").strip()
        contact = " ".join(contact.split())
        if not body:
            raise ExportRefused("the CV is empty")
        if len(body) > MAX_CV_CHARS or len(contact) > MAX_CONTACT_CHARS:
            raise ExportRefused("the CV or the contact line is too long")
        name = view.profile.display_name
        contact_skills, contact_numbers = unsupported_contact(contact, view.profile)
        titles = [section.title for section in view.profile.sections]
        skills, numbers = unsupported_claims(
            body,
            view.profile,
            title=view.job.title,
            company=view.job.company,
            employer_sentences=False,
            own_lines=(
                name,
                "" if contact_skills or contact_numbers else contact,
                *(HEADING + title for title in (SKILLS_HEADING, *titles)),
            ),
        )
        message = refusal((*skills, *contact_skills), (*numbers, *contact_numbers))
        if message:
            raise ExportRefused(message)
        return renderer.render(CvDocument(name, contact, body))
