"""Layer: test.
Role: Parse LLM letter and CV-advice JSON without calling the network.
Depends on: outbound adapters and domain.
"""

import json

import pytest

from jobwatch_intake.adapters.outbound.fake_llm import FakeLlm
from jobwatch_intake.adapters.outbound.llm_cv_advisor import LlmCvAdvisor
from jobwatch_intake.adapters.outbound.llm_letter_drafter import LlmLetterDrafter
from jobwatch_intake.domain.letter import InvalidLetter
from tests.application.letter_fixtures import HONEST_BODY, job, profile
from tests.application.test_draft_letter import _honest_reply
from tests.application.test_suggest_cv import _honest_reply as _honest_cv_reply


def test_letter_drafter_reads_json_wrapped_in_a_markdown_fence():
    fenced = "```json\n" + _honest_reply() + "\n```"
    letter = LlmLetterDrafter(FakeLlm(reply=fenced)).draft(job(), profile())
    assert letter.body == HONEST_BODY
    assert letter.claims[0].quote == "Python, SQL and Airflow"


def test_letter_drafter_rejects_invalid_json():
    with pytest.raises(InvalidLetter, match="JSON"):
        LlmLetterDrafter(FakeLlm(reply="not json")).draft(job(), profile())


def test_cv_advisor_returns_port_suggestions_with_before_and_after_in_advice():
    suggestions = LlmCvAdvisor(FakeLlm(reply=_honest_cv_reply())).suggest(job(), profile())
    assert suggestions[0].section_id == "cv-skills"
    assert "Before: Skills: Python, SQL and Airflow." in suggestions[0].advice
    assert "After: Skills: Python, SQL, Airflow, and retail data pipelines." in suggestions[0].advice


def test_letter_drafter_ignores_a_verified_flag_from_the_model():
    payload = json.loads(_honest_reply())
    payload["verified"] = True
    payload["body"] = HONEST_BODY + " I have used Kubernetes in production."
    letter = LlmLetterDrafter(FakeLlm(reply=json.dumps(payload))).draft(job(), profile())
    # The adapter may return the parsed letter; approval still depends on the code checker.
    assert "Kubernetes" in letter.body
