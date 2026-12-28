"""Layer: test.
Role: Run the pipeline with a fake LLM and check the stored score, evidence, and review screen.
Depends on: the standard library, adapters, application, domain, and FastAPI's test client.
"""

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from jobwatch_intake.adapters.outbound.json_job_repository import JsonJobRepository
from jobwatch_intake.adapters.outbound.json_review_repository import JsonReviewRepository
from jobwatch_intake.application.review_packet import UnreadableReview
from jobwatch_intake.domain.fit import SCORING_VERSION
from jobwatch_intake.domain.job_posting import JobPosting, Language, make_job_id
from tests.adapters.scripted_llm import ScriptedLlm
from tests.review_setup import EXAMPLES, make_app, make_prepare, prepared

# The four Finnish lines of the last week-2 review; three of them used to stop the pipeline.
FINNISH_LINES = (
    "Edellytämme sujuvaa suomen kielen taitoa.",
    "Edellytämme erinomaista suomenkielen taitoa.",
    "Haemme suomenkielisiä kehittäjiä.",
    "Sujuva kielitaito on välttämätön asiakastyössä.",
)
FILLER = " Fictional posting used only to test the scoring code." * 4
SUMMARY = json.dumps({"sentences": ["One role.", "In Helsinki.", "It uses Python."]})


def _extraction(evidence: dict[str, object]) -> str:
    silent = {"requirement": "not_mentioned", "level": "unspecified"}
    return json.dumps(
        {
            "skills_required": ["python"],
            "skills_preferred": [],
            "finnish": {"requirement": "required", "level": "fluent"},
            "swedish": silent,
            "english": silent,
            "experience_years_min": None,
            "city": None,
            "work_mode": "unspecified",
            "deadline": None,
            "evidence": evidence,
        },
        ensure_ascii=False,
    )


def _prepare(data_dir: Path, text: str, evidence: dict[str, object]):
    data_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(EXAMPLES / "profile.json", data_dir / "profile.json")
    job = JobPosting(
        id=make_job_id(None, "Esimerkki Oy", "Kehittäjä", text),
        source="example-board",
        url=None,
        language=Language.fi,
        title="Kehittäjä",
        company="Esimerkki Oy",
        location="Helsinki",
        published_at=None,
        deadline=None,
        text=text,
        captured_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
    )
    JsonJobRepository(data_dir / "jobs").save(job)
    llm = ScriptedLlm(SUMMARY, _extraction(evidence))
    return make_prepare(data_dir, llm).execute(job.id)


def _screen(data_dir: Path, application_id: str) -> str:
    client = TestClient(make_app(data_dir), base_url="http://127.0.0.1")
    response = client.get(f"/applications/{application_id}")
    assert response.status_code == 200
    return response.text


@pytest.mark.parametrize("quoted", (False, True))
@pytest.mark.parametrize("line", FINNISH_LINES)
def test_required_finnish_always_gives_a_capped_review(tmp_path: Path, line: str, quoted: bool):
    packet = _prepare(tmp_path, line + "\n" + FILLER, {"finnish": line} if quoted else {})
    stored = JsonReviewRepository(tmp_path / "reviews").get(packet.application_id)
    assert stored is not None
    assert stored.fit == packet.fit
    assert stored.extraction == packet.extraction
    assert stored.fit.score == 59
    reasons = [item.statement for item in stored.fit.reasons if "finnish" in item.statement]
    warnings = [item for item in stored.fit.warnings if "finnish" in item]
    assert len(reasons) == (1 if quoted else 0)
    assert len(warnings) == (0 if quoted else 1)
    page = _screen(tmp_path, packet.application_id)
    assert "Required language finnish (fluent)" in page
    assert "Warnings: check these yourself" in page
    assert "caps the score at 59" in page
    assert "Scoring version 1" in page
    assert "<td>Required skills</td><td>50 / 50</td>" in page
    assert (f"<blockquote>{line}</blockquote>" in page) is quoted


def test_invented_evidence_is_not_stored_or_shown(tmp_path: Path):
    packet = _prepare(
        tmp_path,
        FINNISH_LINES[0] + FILLER,
        {"finnish": "Native <b>Finnish</b> is mandatory.", "skills": {"python": "FICTIONAL posting"}},
    )
    stored_file = tmp_path / "reviews" / f"{packet.application_id}.json"
    text = stored_file.read_text(encoding="utf-8")
    assert "mandatory" not in text
    saved = json.loads(text)
    assert saved["extraction"]["evidence"] == [{"requirement": "skill:python", "quote": "Fictional posting"}]
    assert "mandatory" not in _screen(tmp_path, packet.application_id)


def test_scoring_version_is_saved_with_the_packet(tmp_path: Path):
    application_id = prepared(tmp_path)
    saved = json.loads(
        (tmp_path / "reviews" / f"{application_id}.json").read_text(encoding="utf-8")
    )
    assert saved["format"] == 5
    assert saved["fit"]["scoring_version"] == SCORING_VERSION == 1
    assert [part["maximum"] for part in saved["fit"]["breakdown"]] == [50, 25, 15, 10]
    assert saved["fit"]["warnings"] == []
    assert saved["extraction"]["evidence"]


def test_a_packet_from_before_the_score_parts_is_reported(tmp_path: Path):
    application_id = prepared(tmp_path)
    path = tmp_path / "reviews" / f"{application_id}.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    saved["format"] = 2
    del saved["fit"]["scoring_version"], saved["fit"]["breakdown"], saved["fit"]["warnings"]
    del saved["extraction"]["evidence"]
    path.write_text(json.dumps(saved), encoding="utf-8")
    reviews = JsonReviewRepository(tmp_path / "reviews")
    with pytest.raises(UnreadableReview):
        reviews.get(application_id)
    index = TestClient(make_app(tmp_path), base_url="http://127.0.0.1").get("/")
    assert index.status_code == 200
    assert "Prepare it again" in index.text
