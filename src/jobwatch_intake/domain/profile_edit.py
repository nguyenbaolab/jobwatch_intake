"""Layer: domain.
Role: Change the CV sections of a profile. cv_text, the original CV, is never changed.
Depends on: the standard library and domain.profile.

A section the person adds or rewrites is marked as theirs. Nothing here writes or rewrites any text.
"""

from __future__ import annotations

from dataclasses import replace

from jobwatch_intake.domain.profile import CvSection, InvalidProfile, Profile, SectionKind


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
    section = CvSection(section_id or _new_id(profile, kind), kind, title, text, True)
    if old is None:
        return replace(profile, sections=(*profile.sections, section))
    if (section.title, section.text) == (old.title, old.text):
        section = replace(section, added_by_user=old.added_by_user)
    sections = tuple(section if item.id == old.id else item for item in profile.sections)
    return replace(profile, sections=sections)


def remove_section(profile: Profile, section_id: str) -> Profile:
    """Raise InvalidProfile when there is no such section or it is the last one."""
    profile.section(section_id)
    others = tuple(item for item in profile.sections if item.id != section_id)
    if not others:
        raise InvalidProfile([("sections", "at least one CV section is required")])
    return replace(profile, sections=others)
