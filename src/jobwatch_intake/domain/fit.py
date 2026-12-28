"""Layer: domain.
Role: Score how well a profile matches a posting's requirements, and explain the score.
Depends on: the standard library and the other domain modules.

The score is a pure function. A reason always quotes the saved posting. A point that no quote backs,
and a part that counted in full because the posting stated nothing, become warnings.
The weights and the threshold are first guesses; raise SCORING_VERSION when any of them changes.
"""

from __future__ import annotations

from dataclasses import dataclass

from jobwatch_intake.domain.evidence import skill_requirement, verified_evidence
from jobwatch_intake.domain.gold_label import Level, Requirement, WorkMode
from jobwatch_intake.domain.job_posting import JOB_ID_PATTERN, JobPosting
from jobwatch_intake.domain.profile import Profile
from jobwatch_intake.domain.scoring import Extraction

SCORING_VERSION = 1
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

NOT_BACKED = "No quote from the posting backs this; check the posting yourself."
NO_REQUIREMENTS = (
    "No required skill, language, or experience was found in the posting, "
    "so a high score says little about your fit."
)


class InvalidFit(Exception):
    """The fit assessment breaks a business rule. errors is a list of (field, reason)."""

    def __init__(self, errors: list[tuple[str, str]]):
        self.errors = errors
        super().__init__("; ".join(f"{field}: {message}" for field, message in errors))


@dataclass(frozen=True)
class FitReason:
    statement: str
    quote: str

    def __post_init__(self) -> None:
        statement = self.statement.strip() if isinstance(self.statement, str) else self.statement
        quote = self.quote.strip() if isinstance(self.quote, str) else self.quote
        object.__setattr__(self, "statement", statement)
        object.__setattr__(self, "quote", quote)
        errors: list[tuple[str, str]] = []
        if not isinstance(statement, str) or statement == "":
            errors.append(("statement", "statement must not be empty"))
        if not isinstance(quote, str) or quote == "":
            errors.append(("quote", "a reason must include a quote from the posting"))
        if errors:
            raise InvalidFit(errors)


@dataclass(frozen=True)
class ScorePart:
    """The points one part of the formula gave, out of its weight."""

    name: str
    points: int
    maximum: int


@dataclass(frozen=True)
class FitAssessment:
    """Fit of one posting to one profile."""

    job_id: str
    reasons: tuple[FitReason, ...]
    score: int | None = None
    breakdown: tuple[ScorePart, ...] = ()
    warnings: tuple[str, ...] = ()
    scoring_version: int = SCORING_VERSION

    def __post_init__(self) -> None:
        reasons = tuple(self.reasons)
        object.__setattr__(self, "reasons", reasons)
        object.__setattr__(self, "breakdown", tuple(self.breakdown))
        object.__setattr__(self, "warnings", tuple(self.warnings))
        errors: list[tuple[str, str]] = []
        if not isinstance(self.job_id, str) or JOB_ID_PATTERN.fullmatch(self.job_id) is None:
            errors.append(("job_id", "job_id must match ^job-[0-9a-f]{12}$"))
        for index, reason in enumerate(reasons):
            if not isinstance(reason, FitReason):
                errors.append((f"reasons[{index}]", "each reason must be a FitReason"))
        score = self.score
        if score is not None and (
            isinstance(score, bool) or not isinstance(score, int) or score < 0 or score > 100
        ):
            errors.append(("score", "score must be from 0 to 100 when present"))
        if errors:
            raise InvalidFit(errors)

    @classmethod
    def create(
        cls,
        job_id: str,
        job_text: str,
        reasons: tuple[FitReason, ...],
        score: int | None = None,
        breakdown: tuple[ScorePart, ...] = (),
        warnings: tuple[str, ...] = (),
    ) -> FitAssessment:
        assessment = cls(
            job_id=job_id,
            reasons=reasons,
            score=score,
            breakdown=breakdown,
            warnings=warnings,
        )
        errors: list[tuple[str, str]] = []
        if not isinstance(job_text, str):
            errors.append(("job_text", "job_text must be a string"))
        else:
            for index, reason in enumerate(assessment.reasons):
                if reason.quote not in job_text:
                    errors.append(
                        (f"reasons[{index}].quote", "quote must be a verbatim substring of the job text")
                    )
        if errors:
            raise InvalidFit(errors)
        return assessment


def _round_points(weight: int, matched: int, total: int) -> int:
    if total <= 0:
        return weight
    return int(round(weight * matched / total))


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
    """Return a 0-100 fit score with its parts, quoted reasons, and warnings.

    Missing evidence never changes the score and never fails: the statement becomes a warning.
    """
    quotes = {
        item.requirement: item.quote for item in verified_evidence(job.text, extraction.evidence)
    }
    reasons: list[FitReason] = []
    warnings: list[str] = []

    def explain(statement: str, requirement: str) -> None:
        quote = quotes.get(requirement)
        if quote is None:
            warnings.append(f"{statement} {NOT_BACKED}")
        else:
            reasons.append(FitReason(statement=statement, quote=quote))

    profile_skills = set(profile.skills)
    required_skills = tuple(extraction.skills_required)
    matched_skills = tuple(skill for skill in required_skills if skill in profile_skills)
    skill_points = _round_points(SKILL_WEIGHT, len(matched_skills), len(required_skills))
    for skill in required_skills:
        where = "on your profile" if skill in profile_skills else "not on your profile"
        explain(f'Required skill "{skill}": {where}.', skill_requirement(skill))
    if not required_skills:
        warnings.append(
            "No required skill was found in the posting, so skills count in full "
            f"({skill_points}/{SKILL_WEIGHT})."
        )

    spoken = _profile_languages(profile)
    required_languages = _required_languages(extraction)
    met_languages = tuple(
        name for name, level in required_languages if _meets_language(spoken, name, level)
    )
    missing_languages = tuple(
        name for name, _level in required_languages if name not in met_languages
    )
    language_points = _round_points(
        LANGUAGE_WEIGHT, len(met_languages), len(required_languages)
    )
    for name, level in required_languages:
        wanted = name if level == Level.unspecified else f"{name} ({level.value})"
        if name in met_languages:
            explain(f"Required language {wanted}: on your profile.", name)
        else:
            explain(
                f"Required language {wanted}: missing from your profile or below that level, "
                f"so the score stays below {FIT_THRESHOLD}.",
                name,
            )
    if not required_languages:
        warnings.append(
            "No required language was found in the posting, so languages count in full "
            f"({language_points}/{LANGUAGE_WEIGHT})."
        )

    years_needed = extraction.experience_years_min
    if years_needed is None or years_needed == 0 or profile.years_experience >= years_needed:
        years_points = YEARS_WEIGHT
    else:
        years_points = _round_points(YEARS_WEIGHT, profile.years_experience, years_needed)
    if years_needed is None:
        warnings.append(
            "No minimum experience was found in the posting, so experience counts in full "
            f"({years_points}/{YEARS_WEIGHT})."
        )
    else:
        explain(
            f"Your profile has {profile.years_experience} years of experience; "
            f"the posting asks for {years_needed}.",
            "experience_years_min",
        )

    city = extraction.city.strip() if isinstance(extraction.city, str) else None
    remote = extraction.work_mode == WorkMode.remote
    location_match = remote or city is None or city.lower() == profile.location.strip().lower()
    location_points = LOCATION_WEIGHT if location_match else 0
    if remote:
        explain("The posting is remote, so location matches.", "work_mode")
    elif city is None:
        warnings.append(
            "No city was found in the posting, so location counts in full "
            f"({location_points}/{LOCATION_WEIGHT})."
        )
    elif location_match:
        explain(f'Your location matches "{city}".', "city")
    else:
        explain(f'Your location {profile.location} does not match "{city}".', "city")

    if not required_skills and not required_languages and years_needed is None:
        warnings.insert(0, NO_REQUIREMENTS)

    score = skill_points + language_points + years_points + location_points
    if missing_languages:
        score = min(score, MISSING_REQUIRED_LANGUAGE_CAP)
    score = max(0, min(100, score))
    return FitAssessment.create(
        job.id,
        job.text,
        tuple(reasons),
        score=score,
        breakdown=(
            ScorePart("Required skills", skill_points, SKILL_WEIGHT),
            ScorePart("Required languages", language_points, LANGUAGE_WEIGHT),
            ScorePart("Experience", years_points, YEARS_WEIGHT),
            ScorePart("Location", location_points, LOCATION_WEIGHT),
        ),
        warnings=tuple(warnings),
    )
