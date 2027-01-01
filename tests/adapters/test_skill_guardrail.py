"""Layer: test.
Role: The guardrail where it is used: the save_draft tool and the review that is prepared.
Depends on: adapters, application, and a temp data directory.
"""

import json
from pathlib import Path

from jobwatch_intake.adapters.outbound.demo_fake_llm import DemoFakeLlm, default_examples_dir
from jobwatch_intake.adapters.outbound.json_profile_repository import JsonProfileRepository
from tests.mcp_setup import files_in, ok, refused
from tests.review_setup import make_prepare, save_example_job


def draft(job_id: str, text: str, key: str = "k") -> dict:
    return {"job_id": job_id, "draft_text": text, "idempotency_key": key}


def with_profile(data_dir: Path) -> str:
    job_id = save_example_job(data_dir)
    profile = JsonProfileRepository(default_examples_dir() / "profile.json").load()
    JsonProfileRepository(data_dir / "profile.json").save(profile)
    return job_id


def test_a_draft_with_a_made_up_skill_writes_nothing(tmp_path: Path):
    job_id = with_profile(tmp_path)
    before = files_in(tmp_path)
    message = refused(tmp_path, "jobwatch_save_draft", draft(job_id, "I am an Azure expert."))
    assert "Azure" in message and "Nothing was written" in message
    assert files_in(tmp_path) == before
    # The refused key was not used up, so the corrected text is saved under it.
    ok(tmp_path, "jobwatch_save_draft", draft(job_id, "I use Python."))


def test_without_a_profile_no_skill_counts_as_true(tmp_path: Path):
    job_id = save_example_job(tmp_path)
    (tmp_path / "profile.json").unlink(missing_ok=True)
    refused(tmp_path, "jobwatch_save_draft", draft(job_id, "I use Python."))
    ok(tmp_path, "jobwatch_save_draft", draft(job_id, "I would like to apply."))


def test_a_made_up_skill_in_the_extraction_is_shown_and_not_scored(tmp_path: Path):
    job_id = with_profile(tmp_path)
    examples = tmp_path / "llm"
    (examples / "llm").mkdir(parents=True)
    source = default_examples_dir()
    for path in (source / "llm").glob("*.json"):
        reply = json.loads(path.read_text(encoding="utf-8"))
        if "skills_required" in reply:
            reply["skills_required"].append("kubernetes")
        (examples / "llm" / path.name).write_text(json.dumps(reply), encoding="utf-8")

    packet = make_prepare(tmp_path, DemoFakeLlm(examples)).execute(job_id)

    assert "kubernetes" not in packet.extraction.skills_required
    assert "kubernetes" in packet.fit.warnings[0]
    assert all(suggestion.skill != "kubernetes" for suggestion in packet.cv_suggestions)
