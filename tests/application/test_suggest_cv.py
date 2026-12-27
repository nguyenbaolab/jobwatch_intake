"""Layer: test.
Role: Suggest CV edits with before and after text, without changing the CV.
Depends on: application, adapters.outbound, and domain.
"""

import json

import pytest

from jobwatch_intake.adapters.outbound.fake_llm import FakeLlm
from jobwatch_intake.adapters.outbound.llm_cv_advisor import LlmCvAdvisor
from jobwatch_intake.application.suggest_cv import SuggestCv
from jobwatch_intake.domain.letter import InvalidLetter
from tests.application.letter_fixtures import job, profile


def _honest_reply() -> str:
    return json.dumps(
        {
            "suggestions": [
                {
                    "section_id": "cv-skills",
                    "before": "Skills: Python, SQL and Airflow.",
                    "after": "Python, SQL and Airflow.",
                    "reason": "Lead with the skill names already listed on the CV.",
                }
            ]
        }
    )


def test_suggest_cv_returns_before_and_after_without_changing_the_profile():
    original = profile()
    snapshot = original.cv_text
    llm = FakeLlm(reply=_honest_reply())
    result = SuggestCv(LlmCvAdvisor(llm)).execute(job(), original)
    assert len(result) == 1
    assert result[0].section_id == "cv-skills"
    assert result[0].before == "Skills: Python, SQL and Airflow."
    assert result[0].after == "Python, SQL and Airflow."
    assert "Before:" in result[0].advice
    assert "After:" in result[0].advice
    assert original.cv_text == snapshot
    assert original.section("cv-skills").text == "Skills: Python, SQL and Airflow."
    prompt = "\n".join(message.content for message in llm.calls[0])
    assert "cv-skills" in prompt
    assert job().title in prompt


def test_suggest_cv_is_not_created_without_a_cv():
    llm = FakeLlm(reply=_honest_reply())
    with pytest.raises(InvalidLetter, match="without a CV"):
        SuggestCv(LlmCvAdvisor(llm)).execute(job(), None)
    assert llm.calls == []


def test_suggestion_before_text_must_match_the_current_section():
    payload = json.loads(_honest_reply())
    payload["suggestions"][0]["before"] = "Skills: Kubernetes."
    llm = FakeLlm(reply=json.dumps(payload))
    with pytest.raises(InvalidLetter, match="before"):
        SuggestCv(LlmCvAdvisor(llm)).execute(job(), profile())


def test_suggestion_for_an_unknown_section_is_rejected():
    payload = json.loads(_honest_reply())
    payload["suggestions"][0]["section_id"] = "cv-missing"
    llm = FakeLlm(reply=json.dumps(payload))
    with pytest.raises(InvalidLetter, match="cv-missing"):
        SuggestCv(LlmCvAdvisor(llm)).execute(job(), profile())


def test_suggestion_after_text_cannot_add_a_skill_missing_from_the_section():
    payload = json.loads(_honest_reply())
    payload["suggestions"][0]["after"] = "Python, SQL, Airflow and Kubernetes."
    llm = FakeLlm(reply=json.dumps(payload))
    with pytest.raises(InvalidLetter, match="Kubernetes"):
        SuggestCv(LlmCvAdvisor(llm)).execute(job(), profile())
