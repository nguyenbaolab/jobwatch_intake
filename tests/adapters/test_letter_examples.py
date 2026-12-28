"""Layer: test.
Role: The example letter and suggestions are what the code produces from the example data.
Depends on: domain, inbound draft reading, and example files.
"""

import json

from jobwatch_intake.adapters.outbound.llm_extractor import LlmJobExtractor
from jobwatch_intake.adapters.outbound.demo_fake_llm import DemoFakeLlm
from jobwatch_intake.adapters.outbound.json_job_repository import JsonJobRepository
from jobwatch_intake.adapters.outbound.json_profile_repository import JsonProfileRepository
from jobwatch_intake.domain.cv_advice import suggest_cv_changes
from jobwatch_intake.domain.letter import compose_letter
from tests.review_setup import EXAMPLES, save_example_job


def _example_inputs(tmp_path):
    job_id = save_example_job(tmp_path)
    job = JsonJobRepository(tmp_path / "jobs").get(job_id)
    profile = JsonProfileRepository(tmp_path / "profile.json").load()
    extraction = LlmJobExtractor(DemoFakeLlm(EXAMPLES)).extract(job)
    return job, profile, extraction


def test_example_letter_is_the_composed_letter(tmp_path):
    job, profile, extraction = _example_inputs(tmp_path)
    expected = json.loads((EXAMPLES / "letter-honest.json").read_text(encoding="utf-8"))
    letter = compose_letter(job, profile, extraction)
    assert letter.job_id == expected["job_id"]
    assert letter.body == expected["body"]
    assert list(letter.section_ids) == expected["section_ids"]


def test_example_cv_suggestions_are_the_composed_suggestions(tmp_path):
    _job, profile, extraction = _example_inputs(tmp_path)
    expected = json.loads((EXAMPLES / "cv-suggestions.json").read_text(encoding="utf-8"))
    found = [
        {
            "kind": item.kind.value,
            "advice": item.advice,
            "section_id": item.section_id,
            "skill": item.skill,
        }
        for item in suggest_cv_changes(profile, extraction)
    ]
    assert found == expected["suggestions"]
