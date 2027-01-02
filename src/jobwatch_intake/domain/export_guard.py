"""Layer: domain.
Role: Find the skills and numbers in a text a person is about to export that their profile and CV do
not hold.
Depends on: the standard library, domain.letter_prose, domain.profile, domain.skill_guard, and
domain.tailoring.

Text copied word for word from the profile's sections passes. The rest is checked on words, with the
limits domain.skill_guard states: only the skills in SKILL_NAMES are known.
"""

from __future__ import annotations

import re
from typing import Sequence

from jobwatch_intake.domain.letter_prose import numbers_in
from jobwatch_intake.domain.profile import Profile
from jobwatch_intake.domain.skill_guard import readable, unsupported_skills
from jobwatch_intake.domain.tailoring import section_units

_LIST_NUMBER = re.compile(r"^\s*\d{1,2}[.)]\s+", re.MULTILINE)
_ADDRESS = re.compile(r"\S+@\S+|https?://\S+|www\.\S+")
# In a contact line a phone number or a postcode is expected, a length of time or a share is not.
_CONTACT_CLAIM = re.compile(r"\d+(?:[.,]\d+)?\s*(?:%|\+?\s*years?\b)", re.IGNORECASE)


def _without(text: str, phrase: str) -> str:
    """text with every whole-word occurrence of phrase blanked."""
    if not phrase:
        return text
    return re.sub(rf"(?<!\w){re.escape(phrase)}(?!\w)", " ", text)


def unsupported_claims(
    body: str,
    profile: Profile,
    *,
    title: str = "",
    company: str = "",
    own_lines: Sequence[str] = (),
    own_phrases: Sequence[str] = (),
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The skills not on the profile and the numbers not in the CV, as found in body.

    own_lines are lines that state nothing about a skill (a name, a date, a heading): a line equal
    to one is skipped. own_phrases are fixed sentences and dates the app wrote itself.
    """
    body = readable(body)
    skipped = {" ".join(readable(line).split()) for line in own_lines if line.strip()}
    body = "\n".join(line for line in body.split("\n") if " ".join(line.split()) not in skipped)
    copied = [section.text for section in profile.sections]
    copied += [unit.text for section in profile.sections for unit in section_units(section)]
    for phrase in sorted((*copied, *own_phrases), key=len, reverse=True):
        body = _without(body, readable(phrase))
    # A sentence starting "You" can still be a claim about the sender, so none is passed over.
    skills = unsupported_skills(body, profile.skills, title, company, employer_sentences=False)
    known = numbers_in(
        "\n".join(
            [profile.cv_text, str(profile.years_experience)]
            + [f"{section.title}\n{section.text}" for section in profile.sections]
        )
    )
    numbers = numbers_in(_LIST_NUMBER.sub("", body)) - known
    return skills, tuple(sorted(numbers))


def unsupported_contact(contact: str, profile: Profile) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The same for the contact line, where only skills and claimed years or shares are looked at."""
    text = _ADDRESS.sub(" ", readable(contact))
    claims = tuple(found for found in _CONTACT_CLAIM.findall(text) if found not in profile.cv_text)
    return unsupported_skills(text, profile.skills, employer_sentences=False), claims


def refusal(skills: Sequence[str], numbers: Sequence[str]) -> str:
    """Why nothing was exported, or "" when there is nothing to refuse."""
    found = []
    if skills:
        found.append(f"skills not on your profile: {', '.join(dict.fromkeys(skills))}")
    if numbers:
        found.append(f"numbers not in your CV: {', '.join(dict.fromkeys(numbers))}")
    if not found:
        return ""
    return (
        f"Refused {'; and '.join(found)}. Take them out, or, if they are true, add them to your "
        "profile first (a skill under Skills, a number in a CV section)."
    )
