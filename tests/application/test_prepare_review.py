"""Layer: test.
Role: Full pipeline stores a review packet and leaves the application in draft.
Depends on: application, adapters, and domain.
"""

from pathlib import Path

from jobwatch_intake.adapters.outbound.json_application_repository import JsonApplicationRepository
from jobwatch_intake.adapters.outbound.json_draft_repository import JsonDraftRepository
from jobwatch_intake.domain.application import ApplicationStatus, make_application_id
from tests.review_setup import make_prepare, save_example_job


def test_prepare_review_runs_the_full_pipeline_and_stays_draft(tmp_path: Path):
    job_id = save_example_job(tmp_path)
    packet = make_prepare(tmp_path).execute(job_id)
    application = JsonApplicationRepository(tmp_path / "applications").get(packet.application_id)
    draft = JsonDraftRepository(tmp_path / "drafts").get(packet.draft_id)
    assert packet.job_id == job_id
    assert packet.application_id == make_application_id(job_id)
    assert "junior data engineer" in packet.summary.text.lower()
    assert packet.extraction.skills_required == ("python", "sql", "airflow")
    assert packet.fit.score is not None
    assert packet.letter.section_ids
    assert packet.cv_suggestions
    assert packet.shown is False
    assert application is not None
    assert application.status == ApplicationStatus.draft
    assert draft is not None
    assert draft.letter.body == packet.letter.body
    assert draft.status == "draft"


def test_prepare_review_does_not_open_or_submit(tmp_path: Path):
    job_id = save_example_job(tmp_path)
    packet = make_prepare(tmp_path).execute(job_id)
    stored = JsonApplicationRepository(tmp_path / "applications").get(packet.application_id)
    assert stored is not None
    assert stored.status != ApplicationStatus.submitted
