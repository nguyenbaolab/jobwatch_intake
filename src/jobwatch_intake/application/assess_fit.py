"""Layer: application.
Role: Score how well a profile matches extracted requirements. Scoring is pure and does not call an LLM.
Depends on: the standard library, domain, and the extractor port.
"""

from __future__ import annotations

import re

from jobwatch_intake.application.ports import JobExtractor
from jobwatch_intake.domain.fit import FitAssessment, FitReason, InvalidFit
from jobwatch_intake.domain.gold_label import Level, Requirement, WorkMode
from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.profile import Profile
from jobwatch_intake.domain.scoring import Extraction

FIT_THRESHOLD = 60
SKILL_WEIGHT = 50
LANGUAGE_WEIGHT = 25
YEARS_WEIGHT = 15
LOCATION_WEIGHT = 10
MISSING_REQUIRED_LANGUAGE_CAP = FIT_THRESHOLD - 1

LEVEL_RANK = {
    Level.unspecified: 0,
    Level.basic: 1,
    Level.good: 2,
    Level.fluent: 3,
    Level.native: 4,
}
LANGUAGE_FIELDS = ("finnish", "swedish", "english")
LANGUAGE_NEEDLES = {
    "finnish": (
        "finnish",
        "suomi",
        "suomen",
        "suomea",
        "suomeksi",
        "suomenkielinen",
        "suomenkielistä",
        "suomenkielista",
    ),
    "swedish": (
        "swedish",
        "svenska",
        "ruotsi",
        "ruotsin",
        "ruotsia",
        "ruotsiksi",
    ),
    "english": (
        "english",
        "englanti",
        "englannin",
        "englanniksi",
        "engelska",
    ),
}


def _round_points(weight: int, matched: int, total: int) -> int:
    if total <= 0:
        return weight
    return int(round(weight * matched / total))


def _word_quote(job_text: str, needle: str) -> str | None:
    pattern = re.compile(r"(?<!\w)" + re.escape(needle) + r"(?!\w)", re.IGNORECASE)
    match = pattern.search(job_text)
    if match is None:
        return None
    return job_text[match.start() : match.end()]


def _first_sentence(job_text: str) -> str:
    text = job_text.strip()
    match = re.search(r"[.!?]", text)
    if match is not None:
        sentence = text[: match.end()].strip()
        if sentence:
            return sentence
    return text


def _quote(job: JobPosting, *needles: str) -> str:
    for needle in needles:
        if not needle:
            continue
        found = _word_quote(job.text, needle)
        if found is not None:
            return found
    for fallback in (job.title, job.company, job.location or ""):
        if fallback and fallback in job.text:
            return fallback
        found = _word_quote(job.text, fallback) if fallback else None
        if found is not None:
            return found
    return _first_sentence(job.text)


def _posting_lines(job_text: str) -> tuple[str, ...]:
    lines: list[str] = []
    for raw in job_text.splitlines():
        stripped = raw.strip()
        if stripped and stripped in job_text:
            lines.append(stripped)
        elif raw and raw in job_text:
            lines.append(raw)
    return tuple(lines)


def _language_line_quote(job: JobPosting, names: tuple[str, ...]) -> str:
    needles: list[str] = []
    for name in names:
        needles.extend(LANGUAGE_NEEDLES.get(name, (name,)))
        if name not in needles:
            needles.append(name)
    for line in _posting_lines(job.text):
        for needle in needles:
            if _word_quote(line, needle) is not None:
                return line
    raise InvalidFit(
        [
            (
                "quote",
                "a missing-language reason must quote the posting line that states the requirement",
            )
        ]
    )


def _profile_languages(profile: Profile) -> dict[str, Level]:
    return {item.name.strip().lower(): item.level for item in profile.languages}


def _meets_language(profile_levels: dict[str, Level], name: str, required: Level) -> bool:
    spoken = profile_levels.get(name)
    if spoken is None:
        return False
    if required == Level.unspecified:
        return True
    return LEVEL_RANK[spoken] >= LEVEL_RANK[required]


def _required_languages(extraction: Extraction) -> list[tuple[str, Level]]:
    found: list[tuple[str, Level]] = []
    for name in LANGUAGE_FIELDS:
        need = getattr(extraction, name)
        if need.requirement == Requirement.required:
            found.append((name, need.level))
    return found


def score_fit(job: JobPosting, profile: Profile, extraction: Extraction) -> FitAssessment:
    """Return a 0-100 fit score and reasons that quote the posting. No LLM call."""

    profile_skills = set(profile.skills)
    required_skills = tuple(extraction.skills_required)
    matched_skills = tuple(skill for skill in required_skills if skill in profile_skills)
    missing_skills = tuple(skill for skill in required_skills if skill not in profile_skills)
    skill_points = _round_points(SKILL_WEIGHT, len(matched_skills), len(required_skills))

    spoken = _profile_languages(profile)
    required_languages = _required_languages(extraction)
    met_languages = tuple(
        name for name, level in required_languages if _meets_language(spoken, name, level)
    )
    missing_languages = tuple(
        name for name, level in required_languages if name not in met_languages
    )
    language_points = _round_points(
        LANGUAGE_WEIGHT, len(met_languages), len(required_languages)
    )

    years_needed = extraction.experience_years_min
    if years_needed is None or years_needed == 0 or profile.years_experience >= years_needed:
        years_points = YEARS_WEIGHT
    else:
        years_points = _round_points(YEARS_WEIGHT, profile.years_experience, years_needed)

    city = extraction.city.strip() if isinstance(extraction.city, str) else None
    location_match = (
        extraction.work_mode == WorkMode.remote
        or city is None
        or city.lower() == profile.location.strip().lower()
    )
    location_points = LOCATION_WEIGHT if location_match else 0

    score = skill_points + language_points + years_points + location_points
    if missing_languages:
        score = min(score, MISSING_REQUIRED_LANGUAGE_CAP)
    score = max(0, min(100, score))

    reasons: list[FitReason] = []
    if required_skills:
        skill_quote = _quote(job, *(matched_skills or required_skills), *required_skills)
        if missing_skills:
            statement = (
                f"Required skills matched {len(matched_skills)} of {len(required_skills)}; "
                f"missing {', '.join(missing_skills)} ({skill_points}/{SKILL_WEIGHT})."
            )
        else:
            statement = (
                f"All {len(required_skills)} required skills are on the profile "
                f"({skill_points}/{SKILL_WEIGHT})."
            )
        reasons.append(FitReason(statement=statement, quote=skill_quote))
    else:
        reasons.append(
            FitReason(
                statement=f"The posting lists no required skills ({skill_points}/{SKILL_WEIGHT}).",
                quote=_quote(job, job.title, job.company),
            )
        )

    if missing_languages:
        reasons.append(
            FitReason(
                statement=(
                    "A required language is missing or below the stated level: "
                    + ", ".join(missing_languages)
                    + f" ({language_points}/{LANGUAGE_WEIGHT}). The score stays below {FIT_THRESHOLD}."
                ),
                quote=_language_line_quote(job, missing_languages),
            )
        )
    elif required_languages:
        names = ", ".join(name for name, _level in required_languages)
        reasons.append(
            FitReason(
                statement=(
                    f"Required languages are present on the profile: {names} "
                    f"({language_points}/{LANGUAGE_WEIGHT})."
                ),
                quote=_quote(job, * [name for name, _level in required_languages], "English"),
            )
        )
    else:
        reasons.append(
            FitReason(
                statement=f"The posting names no required language ({language_points}/{LANGUAGE_WEIGHT}).",
                quote=_quote(job, job.title, "English", "Finnish"),
            )
        )

    if years_needed is None:
        years_statement = f"The posting states no minimum years ({years_points}/{YEARS_WEIGHT})."
        years_quote = _quote(job, "experience", "year", job.title)
    else:
        years_statement = (
            f"The profile has {profile.years_experience} years; the posting asks for "
            f"{years_needed} ({years_points}/{YEARS_WEIGHT})."
        )
        years_quote = _quote(job, f"{years_needed} year", f"{years_needed} years", "year", "experience")
    reasons.append(FitReason(statement=years_statement, quote=years_quote))

    if extraction.work_mode == WorkMode.remote:
        location_statement = f"The posting is remote, so location matches ({location_points}/{LOCATION_WEIGHT})."
        location_quote = _quote(job, "remote", city or "", job.location or "", job.title)
    elif city is None:
        location_statement = f"The posting names no city ({location_points}/{LOCATION_WEIGHT})."
        location_quote = _quote(job, job.location or "", job.title)
    elif location_match:
        location_statement = (
            f"The profile location matches {city} ({location_points}/{LOCATION_WEIGHT})."
        )
        location_quote = _quote(job, city, job.location or "")
    else:
        location_statement = (
            f"The profile location {profile.location} does not match {city} "
            f"({location_points}/{LOCATION_WEIGHT})."
        )
        location_quote = _quote(job, city, job.location or "")
    reasons.append(FitReason(statement=location_statement, quote=location_quote))

    verdict = "meets" if score >= FIT_THRESHOLD else "is below"
    reasons.append(
        FitReason(
            statement=f"The fit score is {score}, which {verdict} the threshold of {FIT_THRESHOLD}.",
            quote=_quote(job, job.title, job.company, city or ""),
        )
    )
    return FitAssessment.create(job.id, job.text, tuple(reasons), score=score)


class AssessFit:
    def __init__(self, extractor: JobExtractor):
        self._extractor = extractor

    def assess(self, job: JobPosting, profile: Profile) -> FitAssessment:
        extraction = self._extractor.extract(job)
        return score_fit(job, profile, extraction)
