"""Layer: domain.
Role: Change the CV sections of a profile and keep cv_text holding each of them word for word.
Depends on: the standard library and domain.profile.

The person is the only source of these edits. Nothing here writes or rewrites any text.
"""

from __future__ import annotations

from dataclasses import replace

from jobwatch_intake.domain.profile import CvSection, InvalidProfile, Profile, SectionKind


def _cv_without(cv_text: str, old: str, others: tuple[CvSection, ...], new: str) -> str:
    """cv_text with old swapped for new. Text another section still holds is left where it is."""
    if old and old in cv_text and not any(old in section.text for section in others):
        cv_text = cv_text.replace(old, new, 1)
    elif new and new not in cv_text:
        cv_text = f"{cv_text}\n\n{new}"
    while "\n\n\n" in cv_text:
        cv_text = cv_text.replace("\n\n\n", "\n\n")
    return cv_text


def _new_id(profile: Profile, kind: SectionKind) -> str:
    taken = {section.id for section in profile.sections}
    number = 1
    while f"cv-{kind.value}-{number}" in taken:
        number += 1
    return f"cv-{kind.value}-{number}"


def put_section(
    profile: Profile, section_id: str, kind: SectionKind, title: str, text: str
) -> Profile:
    """Replace the section with this id, or add one when section_id is empty.

    Raise InvalidProfile when the result breaks a profile rule.
    """
    old = profile.section(section_id) if section_id else None
    section = CvSection(section_id or _new_id(profile, kind), kind, title, text)
    others = tuple(item for item in profile.sections if item.id != section.id)
    cv_text = _cv_without(profile.cv_text, old.text if old else "", others, section.text)
    if old is None:
        sections = (*profile.sections, section)
    else:
        sections = tuple(section if item.id == section.id else item for item in profile.sections)
    return replace(profile, sections=sections, cv_text=cv_text)


def remove_section(profile: Profile, section_id: str) -> Profile:
    """Raise InvalidProfile when there is no such section or it is the last one."""
    old = profile.section(section_id)
    others = tuple(item for item in profile.sections if item.id != section_id)
    if not others:
        raise InvalidProfile([("sections", "at least one CV section is required")])
    return replace(
        profile, sections=others, cv_text=_cv_without(profile.cv_text, old.text, others, "")
    )
