"""Layer: domain.
Role: Stop made-up skills: a draft that claims a skill the profile does not list, and a skill the
model reports that the posting does not name.
Depends on: the standard library, domain.fabrication, domain.letter, and domain.scoring.

Both checks are on words, so the same text always gets the same result and no model is needed.
The draft check knows only the skills in SKILL_NAMES: another skill, a skill described in other
words, look-alike letters, or letters spaced apart all pass it.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import replace
from typing import Sequence

from jobwatch_intake.domain.fabrication import split_sentences
from jobwatch_intake.domain.letter import find_skill
from jobwatch_intake.domain.scoring import Extraction

# One line per skill: the ways it is written, separated by "|". Matched whatever the letter case.
_NAMES = """
python
java
javascript|js
typescript
c++
c#
golang
kotlin
scala
php
ruby
sql
postgresql|postgres
mysql
mongodb
redis
kafka
airflow
dbt
apache spark|pyspark
hadoop
snowflake
databricks
bigquery
redshift
azure
aws|amazon web services
gcp|google cloud
kubernetes|k8s
docker
terraform
ansible
jenkins
linux
git
ci/cd
react.js|reactjs
angular
vue|vue.js
node.js|nodejs
django
flask
fastapi
spring boot
.net
power bi|powerbi
tableau
pandas
numpy
scikit-learn|sklearn
pytorch
tensorflow
langchain
machine learning
deep learning
data modelling|data modeling
"""
# These are also ordinary English words, so they count only with this capital letter.
_CAPITALIZED = ("Excel", "Spark", "React", "Rust", "Swift")


def _pattern(form: str) -> str:
    words = r"\s+".join(map(re.escape, form.split()))
    return rf"(?<![\w.]){words}(?!\w|\+\+|#)"


SKILL_NAMES: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (
        forms[0],
        re.compile("|".join(_pattern(form) for form in forms), re.IGNORECASE),
    )
    for forms in (line.split("|") for line in _NAMES.strip().splitlines())
) + tuple((word.lower(), re.compile(_pattern(word))) for word in _CAPITALIZED)

# Words that say the person does not have the skill. The skill, or a list of skills, must follow at
# once: "no experience with Azure" is honest, "no doubt about my Azure skills" is a claim.
_DISCLAIMER = re.compile(
    r"\b(?:(?:have\s+not|haven't|haven’t|never|not\s+yet)\s+(?:used|worked\s+with|tried|learned|learnt)"
    r"|no\s+(?:experience|background)\s+(?:with|in|of)"
    r"|(?:want|keen|eager|hope|hoping|plan|planning|would\s+like|would\s+love)\s+to\s+learn"
    r"|(?:currently|now)\s+learning)\s+(?:(?:the|any|either)\s+)?",
    re.IGNORECASE,
)
_LIST_GLUE = re.compile(r"\s*(?:,\s*)?(?:(?:and|or|nor)\s+)?", re.IGNORECASE)
_FIRST_PERSON = re.compile(r"\b(?:i|me|my|mine)\b", re.IGNORECASE)
_ABOUT_APPLYING = re.compile(r"\b(?:apply|applying|application)\b", re.IGNORECASE)
# A skill is a thing a person can do, not a statement about the person reading or applying.
_ABOUT_A_PERSON = re.compile(
    r"\b(?:i|my|me|you|your|candidate|applicant|hired|approved|pre-approved|guaranteed)\b",
    re.IGNORECASE,
)
# A Finnish word takes an ending: "Pythonilla". This many extra letters still count.
_ENDING = 5


def readable(text: str) -> str:
    """The text without characters a person does not see, which could split a word in two."""
    return "".join(
        char
        for char in unicodedata.normalize("NFKC", text)
        if unicodedata.category(char) != "Cf"
        and char not in "\u034f\u115f\u1160\u17b4\u17b5\u3164\uffa0"
        and not "\ufe00" <= char <= "\ufe0f"
    )


def _disclaimed(sentence: str) -> list[tuple[int, int]]:
    """The places of skill names that the sentence says the person does not have."""
    found: list[tuple[int, int]] = []
    for lead in _DISCLAIMER.finditer(sentence):
        position = lead.end()
        while True:
            matches = (pattern.match(sentence, position) for _, pattern in SKILL_NAMES)
            match = next((item for item in matches if item is not None), None)
            if match is None:
                break
            found.append(match.span())
            position = _LIST_GLUE.match(sentence, match.end()).end()
    return found


def unsupported_skills(
    text: str,
    profile_skills: Sequence[str],
    title: str = "",
    company: str = "",
    employer_sentences: bool = True,
) -> tuple[str, ...]:
    """Skills the text claims and the profile does not list, as they are written, each once.

    A sentence about the employer ("Your team uses Azure.") and a skill the sentence says the
    person lacks or wants to learn are not claims. The posting's title and company are passed
    over in a sentence about applying. employer_sentences=False is for a text that is exported as the
    person's own, where such a sentence can still claim a skill for them.
    """
    listed = " , ".join(profile_skills)
    known = {name for name, pattern in SKILL_NAMES if pattern.search(listed)}
    # A profile may list one of the capitalized words in lower case.
    known |= {skill.strip().lower() for skill in profile_skills}
    found: dict[str, str] = {}
    for sentence in split_sentences(readable(text)):
        if (
            employer_sentences
            and sentence.casefold().startswith(("you ", "your "))
            and not _FIRST_PERSON.search(sentence)
        ):
            continue
        if _ABOUT_APPLYING.search(sentence):
            for name in (title, company):
                if name.strip():
                    sentence = re.sub(re.escape(name.strip()), " ", sentence, flags=re.IGNORECASE)
        excused = _disclaimed(sentence)
        for name, pattern in SKILL_NAMES:
            if name in known:
                continue
            for match in pattern.finditer(sentence):
                if match.span() not in excused:
                    found.setdefault(name, match.group(0))
                    break
    return tuple(found.values())


def _canonical(skill: str) -> str:
    """One name for the ways SKILL_NAMES knows a skill is written; else the skill in lower case."""
    text = " ".join(skill.split())
    for name, pattern in SKILL_NAMES:
        if pattern.fullmatch(text):
            return name
    return text.lower()


def named_skills(text: str) -> tuple[str, ...]:
    """Skills of SKILL_NAMES that the text mentions. Any other skill is not seen."""
    text = readable(text)
    return tuple(name for name, pattern in SKILL_NAMES if pattern.search(text))


def match_skills(
    wanted: Sequence[str], profile_skills: Sequence[str]
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The wanted skills the profile lists, and the ones it does not, each once."""
    have = {_canonical(skill) for skill in profile_skills}
    unique = {_canonical(skill): skill.strip() for skill in wanted if skill.strip()}
    matched = tuple(written for key, written in unique.items() if key in have)
    missing = tuple(written for key, written in unique.items() if key not in have)
    return matched, missing


def _named_in(skill: str, posting: str, inflected: bool) -> bool:
    if _ABOUT_A_PERSON.search(skill):
        return False
    if find_skill(skill, posting) is not None:
        return True
    if not inflected or len(skill) < 4:
        return False
    words = r"\s+".join(rf"{re.escape(word)}\w{{0,{_ENDING}}}" for word in skill.split())
    return re.search(rf"(?<!\w){words}(?!\w)", posting, re.IGNORECASE) is not None


def keep_named_skills(
    extraction: Extraction, posting: str, inflected: bool = False
) -> tuple[Extraction, tuple[str, ...]]:
    """The extraction without skills the posting does not name, and the names that were left out.

    inflected accepts a word with an ending, as in Finnish. A skill the posting writes in another
    way than the model ("k8s" for "kubernetes") is left out too, which is why the names are
    returned to be shown. Words a stranger wrote into the posting are named by it and stay.
    """
    posting = readable(posting)
    dropped: list[str] = []

    def keep(skills: tuple[str, ...]) -> tuple[str, ...]:
        kept = []
        for skill in skills:
            (kept if _named_in(skill, posting, inflected) else dropped).append(skill)
        return tuple(kept)

    checked = replace(
        extraction,
        skills_required=keep(extraction.skills_required),
        skills_preferred=keep(extraction.skills_preferred),
    )
    return checked, tuple(dropped)
