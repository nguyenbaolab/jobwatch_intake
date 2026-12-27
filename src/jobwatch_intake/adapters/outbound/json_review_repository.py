"""Layer: adapters.outbound.
Role: Write each review packet to one JSON file.
Depends on: the standard library, application, domain, and stored DTOs.
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from jobwatch_intake.adapters.outbound.atomic_json import read_json, write_json
from jobwatch_intake.application.review_packet import ReviewPacket
from jobwatch_intake.application.suggest_cv import CvEdit
from jobwatch_intake.domain.fit import FitAssessment, FitReason
from jobwatch_intake.domain.gold_label import LanguageNeed, Level, Requirement, WorkMode
from jobwatch_intake.domain.letter import CoverLetter, LetterClaim
from jobwatch_intake.domain.scoring import Extraction
from jobwatch_intake.domain.summary import JobSummary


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
        "application_id": packet.application_id,
        "job_id": packet.job_id,
        "draft_id": packet.draft_id,
        "prepared_at": packet.prepared_at.isoformat(),
        "shown_at": _iso(packet.shown_at),
        "disregarded_at": _iso(packet.disregarded_at),
        "summary": {"job_id": packet.summary.job_id, "text": packet.summary.text},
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
        },
        "fit": {
            "job_id": packet.fit.job_id,
            "score": packet.fit.score,
            "reasons": [
                {"statement": reason.statement, "quote": reason.quote}
                for reason in packet.fit.reasons
            ],
        },
        "letter": {
            "job_id": packet.letter.job_id,
            "body": packet.letter.body,
            "claims": [
                {
                    "sentence": claim.sentence,
                    "cv_section_id": claim.cv_section_id,
                    "quote": claim.quote,
                }
                for claim in packet.letter.claims
            ],
        },
        "cv_edits": [
            {
                "section_id": edit.section_id,
                "before": edit.before,
                "after": edit.after,
                "reason": edit.reason,
            }
            for edit in packet.cv_edits
        ],
    }


def packet_from_dict(data: dict[str, object]) -> ReviewPacket:
    summary_raw = data["summary"]
    extraction_raw = data["extraction"]
    fit_raw = data["fit"]
    letter_raw = data["letter"]
    edits_raw = data["cv_edits"]
    if not isinstance(summary_raw, dict) or not isinstance(extraction_raw, dict):
        raise ValueError("review packet is missing summary or extraction")
    if not isinstance(fit_raw, dict) or not isinstance(letter_raw, dict):
        raise ValueError("review packet is missing fit or letter")
    if not isinstance(edits_raw, list):
        raise ValueError("review packet is missing cv_edits")
    deadline_raw = extraction_raw.get("deadline")
    deadline = date.fromisoformat(deadline_raw) if isinstance(deadline_raw, str) else None
    reasons_raw = fit_raw.get("reasons")
    claims_raw = letter_raw.get("claims")
    if not isinstance(reasons_raw, list) or not isinstance(claims_raw, list):
        raise ValueError("review packet is missing reasons or claims")
    prepared = _parse_dt(data["prepared_at"])
    if prepared is None:
        raise ValueError("prepared_at is required")
    return ReviewPacket(
        application_id=str(data["application_id"]),
        job_id=str(data["job_id"]),
        summary=JobSummary(job_id=str(summary_raw["job_id"]), text=str(summary_raw["text"])),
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
        ),
        fit=FitAssessment(
            job_id=str(fit_raw["job_id"]),
            reasons=tuple(
                FitReason(statement=str(item["statement"]), quote=str(item["quote"]))
                for item in reasons_raw
                if isinstance(item, dict)
            ),
            score=fit_raw.get("score") if isinstance(fit_raw.get("score"), int) else None,
        ),
        letter=CoverLetter(
            job_id=str(letter_raw["job_id"]),
            body=str(letter_raw["body"]),
            claims=tuple(
                LetterClaim(
                    sentence=str(item["sentence"]),
                    cv_section_id=str(item["cv_section_id"]),
                    quote=str(item["quote"]),
                )
                for item in claims_raw
                if isinstance(item, dict)
            ),
        ),
        cv_edits=tuple(
            CvEdit(
                section_id=str(item["section_id"]),
                before=str(item["before"]),
                after=str(item["after"]),
                reason=str(item["reason"]),
            )
            for item in edits_raw
            if isinstance(item, dict)
        ),
        draft_id=str(data["draft_id"]),
        prepared_at=prepared,
        shown_at=_parse_dt(data.get("shown_at")),
        disregarded_at=_parse_dt(data.get("disregarded_at")),
    )


class JsonReviewRepository:
    def __init__(self, directory: Path):
        self._directory = directory

    def _target(self, application_id: str) -> Path:
        return self._directory / f"{application_id}.json"

    def get(self, application_id: str) -> ReviewPacket | None:
        target = self._target(application_id)
        if not target.exists():
            return None
        data = read_json(target)
        if not isinstance(data, dict):
            return None
        return packet_from_dict(data)

    def save(self, packet: ReviewPacket) -> str:
        return write_json(self._target(packet.application_id), packet_to_dict(packet))

    def list_all(self) -> tuple[ReviewPacket, ...]:
        if not self._directory.exists():
            return ()
        found: list[ReviewPacket] = []
        for path in sorted(self._directory.glob("app-*.json")):
            data = read_json(path)
            if isinstance(data, dict):
                found.append(packet_from_dict(data))
        return tuple(found)
