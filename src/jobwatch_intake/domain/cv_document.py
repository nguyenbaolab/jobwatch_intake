"""Layer: domain.
Role: The text of a CV arranged for one posting, made only from what the profile's sections hold.
Depends on: the standard library, domain.letter, and domain.profile.

Sections are only reordered. The one added part names skills the posting asks for, each written as a
CV section writes it. No line is moved between sections, so nothing changes whose work it was.
"""

from __future__ import annotations

from jobwatch_intake.domain.letter import skills_as_written
from jobwatch_intake.domain.profile import Profile

HEADING = "## "
SKILLS_HEADING = "Skills for this position"


def build_cv_text(
    profile: Profile, section_order: tuple[str, ...], skills: tuple[str, ...]
) -> str:
    """A line starting with "## " is a heading. section_order must name sections of the profile."""
    parts = []
    written = skills_as_written(profile, skills)
    if written:
        parts.append(f"{HEADING}{SKILLS_HEADING}\n{', '.join(written)}")
    order = tuple(dict.fromkeys(section_order))
    order += tuple(section.id for section in profile.sections if section.id not in order)
    previous = ""
    for section_id in order:
        section = profile.section(section_id)
        # Two sections under one heading, such as two jobs, share it.
        heading = "" if section.title == previous else f"{HEADING}{section.title}\n"
        previous = section.title
        parts.append(heading + section.text)
    return "\n\n".join(parts)
