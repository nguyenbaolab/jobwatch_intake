"""Layer: adapters.outbound.
Role: Write each review packet to one JSON file.
Depends on: the standard library, application, domain, and stored DTOs.
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from jobwatch_intake.adapters.outbound.atomic_json import read_json, write_json
from jobwatch_intake.application.review_packet import (
    InvalidReviewPacket,
    ReviewPacket,
    UnreadableReview,
)
from jobwatch_intake.domain.application import APPLICATION_ID_PATTERN
from jobwatch_intake.domain.cv_advice import CvSuggestion, SuggestionKind
from jobwatch_intake.domain.evidence import Evidence
from jobwatch_intake.domain.fit import FitAssessment, FitReason, InvalidFit, ScorePart
from jobwatch_intake.domain.gold_label import LanguageNeed, Level, Requirement, WorkMode
from jobwatch_intake.domain.letter import CoverLetter, InvalidLetter
from jobwatch_intake.domain.scoring import Extraction
from jobwatch_intake.domain.summary import InvalidSummary, JobSummary

# Raise it when the stored shape changes; older files are then reported, not misread.
PACKET_FORMAT = 5
_DAMAGED = (
    AttributeError,
    KeyError,
    TypeError,
    ValueError,
    InvalidFit,
    InvalidLetter,
    InvalidReviewPacket,
    InvalidSummary,
)


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _parse_dt(value: object) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("datetime must be an ISO string")
    return datetime.fromisoformat(value)


def _language(need: LanguageNeed) -> dict[str, str]:
    return {"requirement": need.requirement.value, "level": need.level.value}


def _parse_language(raw: object) -> LanguageNeed:
    data = raw if isinstance(raw, dict) else {}
    return LanguageNeed(
        requirement=Requirement(str(data.get("requirement", "not_mentioned"))),
        level=Level(str(data.get("level", "unspecified"))),
    )


def packet_to_dict(packet: ReviewPacket) -> dict[str, object]:
    extraction = packet.extraction
    return {
        "format": PACKET_FORMAT,
        "application_id": packet.application_id,
        "job_id": packet.job_id,
        "draft_id": packet.draft_id,
        "prepared_at": packet.prepared_at.isoformat(),
        "job_fingerprint": packet.job_fingerprint,
        "profile_fingerprint": packet.profile_fingerprint,
        "shown_at": _iso(packet.shown_at),
        "disregarded_at": _iso(packet.disregarded_at),
        "summary": None
        if packet.summary is None
        else {"job_id": packet.summary.job_id, "text": packet.summary.text},
        "summary_error": packet.summary_error,
        "suggestions_error": packet.suggestions_error,
        "extraction": {
            "job_id": extraction.job_id,
            "skills_required": list(extraction.skills_required),
            "skills_preferred": list(extraction.skills_preferred),
            "finnish": _language(extraction.finnish),
            "swedish": _language(extraction.swedish),
            "english": _language(extraction.english),
            "experience_years_min": extraction.experience_years_min,
            "city": extraction.city,
            "work_mode": extraction.work_mode.value,
            "deadline": None if extraction.deadline is None else extraction.deadline.isoformat(),
            "evidence": [
                {"requirement": item.requirement, "quote": item.quote}
                for item in extraction.evidence
            ],
        },
        "fit": {
            "job_id": packet.fit.job_id,
            "score": packet.fit.score,
            "scoring_version": packet.fit.scoring_version,
            "breakdown": [
                {"name": part.name, "points": part.points, "maximum": part.maximum}
                for part in packet.fit.breakdown
            ],
            "warnings": list(packet.fit.warnings),
            "reasons": [
                {"statement": reason.statement, "quote": reason.quote}
                for reason in packet.fit.reasons
            ],
        },
        "letter": {
            "job_id": packet.letter.job_id,
            "body": packet.letter.body,
            "section_ids": list(packet.letter.section_ids),
        },
        "cv_suggestions": [
            {
                "kind": suggestion.kind.value,
                "advice": suggestion.advice,
                "section_id": suggestion.section_id,
                "skill": suggestion.skill,
            }
            for suggestion in packet.cv_suggestions
        ],
    }


def packet_from_dict(data: dict[str, object]) -> ReviewPacket:
    summary_raw = data["summary"]
    extraction_raw = data["extraction"]
    fit_raw = data["fit"]
    letter_raw = data["letter"]
    suggestions_raw = data["cv_suggestions"]
    if not isinstance(summary_raw, (dict, type(None))) or not isinstance(extraction_raw, dict):
        raise ValueError("review packet is missing summary or extraction")
    if not isinstance(fit_raw, dict) or not isinstance(letter_raw, dict):
        raise ValueError("review packet is missing fit or letter")
    if not isinstance(suggestions_raw, list):
        raise ValueError("review packet is missing cv_suggestions")
    deadline_raw = extraction_raw.get("deadline")
    deadline = date.fromisoformat(deadline_raw) if isinstance(deadline_raw, str) else None
    reasons_raw = fit_raw.get("reasons")
    sections_raw = letter_raw.get("section_ids")
    if not isinstance(reasons_raw, list) or not isinstance(sections_raw, list):
        raise ValueError("review packet is missing reasons or letter sections")
    prepared = _parse_dt(data["prepared_at"])
    if prepared is None:
        raise ValueError("prepared_at is required")
    return ReviewPacket(
        application_id=str(data["application_id"]),
        job_id=str(data["job_id"]),
        summary=None
        if summary_raw is None
        else JobSummary(job_id=str(summary_raw["job_id"]), text=str(summary_raw["text"])),
        summary_error=str(data["summary_error"]),
        suggestions_error=str(data["suggestions_error"]),
        extraction=Extraction(
            job_id=str(extraction_raw["job_id"]),
            skills_required=tuple(extraction_raw.get("skills_required") or ()),
            skills_preferred=tuple(extraction_raw.get("skills_preferred") or ()),
            finnish=_parse_language(extraction_raw.get("finnish")),
            swedish=_parse_language(extraction_raw.get("swedish")),
            english=_parse_language(extraction_raw.get("english")),
            experience_years_min=extraction_raw.get("experience_years_min"),  # type: ignore[arg-type]
            city=extraction_raw.get("city") if isinstance(extraction_raw.get("city"), str) else None,
            work_mode=WorkMode(str(extraction_raw.get("work_mode", "unspecified"))),
            deadline=deadline,
            evidence=tuple(
                Evidence(requirement=str(item["requirement"]), quote=str(item["quote"]))
                for item in extraction_raw["evidence"]
            ),
        ),
        fit=FitAssessment(
            job_id=str(fit_raw["job_id"]),
            reasons=tuple(
                FitReason(statement=str(item["statement"]), quote=str(item["quote"]))
                for item in reasons_raw
                if isinstance(item, dict)
            ),
            score=fit_raw.get("score") if isinstance(fit_raw.get("score"), int) else None,
            breakdown=tuple(
                ScorePart(
                    name=str(item["name"]),
                    points=int(item["points"]),
                    maximum=int(item["maximum"]),
                )
                for item in fit_raw["breakdown"]
            ),
            warnings=tuple(str(item) for item in fit_raw["warnings"]),
            scoring_version=int(fit_raw["scoring_version"]),
        ),
        letter=CoverLetter(
            job_id=str(letter_raw["job_id"]),
            body=str(letter_raw["body"]),
            section_ids=tuple(str(item) for item in sections_raw),
        ),
        cv_suggestions=tuple(
            CvSuggestion(
                kind=SuggestionKind(item["kind"]),
                advice=str(item["advice"]),
                section_id=None if item.get("section_id") is None else str(item["section_id"]),
                skill=None if item.get("skill") is None else str(item["skill"]),
            )
            for item in suggestions_raw
        ),
        draft_id=str(data["draft_id"]),
        prepared_at=prepared,
        job_fingerprint=str(data["job_fingerprint"]),
        profile_fingerprint=str(data["profile_fingerprint"]),
        shown_at=_parse_dt(data.get("shown_at")),
        disregarded_at=_parse_dt(data.get("disregarded_at")),
    )


class JsonReviewRepository:
    def __init__(self, directory: Path):
        self._directory = directory

    def _target(self, application_id: str) -> Path:
        return self._directory / f"{application_id}.json"

    def _load(self, target: Path, application_id: str) -> ReviewPacket:
        try:
            data = read_json(target)
            if not isinstance(data, dict) or data.get("format") != PACKET_FORMAT:
                raise UnreadableReview(application_id)
            return packet_from_dict(data)
        except _DAMAGED as exc:
            raise UnreadableReview(application_id) from exc

    def get(self, application_id: str) -> ReviewPacket | None:
        target = self._target(application_id)
        if not target.exists():
            return None
        return self._load(target, application_id)

    def save(self, packet: ReviewPacket) -> str:
        return write_json(self._target(packet.application_id), packet_to_dict(packet))

    def _scan(self) -> tuple[list[ReviewPacket], list[str]]:
        readable: list[ReviewPacket] = []
        unreadable: list[str] = []
        if not self._directory.exists():
            return readable, unreadable
        for path in sorted(self._directory.glob("app-*.json")):
            if APPLICATION_ID_PATTERN.fullmatch(path.stem) is None:
                continue
            try:
                readable.append(self._load(path, path.stem))
            except UnreadableReview:
                unreadable.append(path.stem)
        return readable, unreadable

    def list_all(self) -> tuple[ReviewPacket, ...]:
        return tuple(self._scan()[0])

    def list_unreadable(self) -> tuple[str, ...]:
        return tuple(self._scan()[1])
