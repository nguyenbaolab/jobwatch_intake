"""Layer: test.
Role: Draft a letter through the LLM port and reject fabricated claims.
Depends on: application, adapters.outbound, and domain.
"""

import json

import pytest

from jobwatch_intake.adapters.outbound.fake_llm import FakeLlm
from jobwatch_intake.adapters.outbound.llm_letter_drafter import LlmLetterDrafter
from jobwatch_intake.application.check_claims import StrictClaimChecker, letter_is_approvable
from jobwatch_intake.application.draft_letter import DraftLetter
from jobwatch_intake.domain.letter import InvalidLetter
from tests.application.letter_fixtures import HONEST_BODY, job, profile


def _honest_reply() -> str:
    return json.dumps(
        {
            "body": HONEST_BODY,
            "claims": [
                {
                    "sentence": "I have used Python, SQL and Airflow.",
                    "cv_section_id": "cv-skills",
                    "quote": "Python, SQL and Airflow",
                },
                {
                    "sentence": "I have 2 years of project work.",
                    "cv_section_id": "cv-summary",
                    "quote": "2 years of project work",
                },
                {
                    "sentence": "I built retail data pipelines at Example Labs Oy.",
                    "cv_section_id": "cv-experience-1",
                    "quote": "built retail data pipelines with Python and SQL at Example Labs Oy",
                },
                {
                    "sentence": "I hold a BSc Information Systems from Example University.",
                    "cv_section_id": "cv-education-1",
                    "quote": "BSc Information Systems, Example University",
                },
            ],
            "verified": True,
        }
    )


def _use_case(reply: str) -> tuple[DraftLetter, FakeLlm]:
    llm = FakeLlm(reply=reply)
    drafter = LlmLetterDrafter(llm)
    return DraftLetter(drafter, StrictClaimChecker()), llm


def test_draft_letter_calls_the_llm_port_and_returns_an_approvable_draft():
    use_case, llm = _use_case(_honest_reply())
    result = use_case.execute(job(), profile())
    assert result.letter.body == HONEST_BODY
    assert result.approvable is True
    assert result.letter.claims[0].cv_section_id == "cv-skills"
    assert result.letter.claims[0].quote in profile().cv_text
    prompt = "\n".join(message.content for message in llm.calls[0])
    assert "cv-skills" in prompt
    assert "Python, SQL and Airflow" in prompt
    assert job().text in prompt
    assert letter_is_approvable(result.letter, profile(), job()) is True


def test_draft_letter_is_not_created_without_a_cv():
    use_case, llm = _use_case(_honest_reply())
    with pytest.raises(InvalidLetter, match="without a CV"):
        use_case.execute(job(), None)
    assert llm.calls == []


def test_fake_llm_that_invents_a_skill_is_rejected():
    payload = json.loads(_honest_reply())
    payload["body"] = HONEST_BODY + " I have used Kubernetes in production."
    payload["claims"].append(
        {
            "sentence": "I have used Kubernetes in production.",
            "cv_section_id": "cv-skills",
            "quote": "Python, SQL and Airflow",
        }
    )
    use_case, _llm = _use_case(json.dumps(payload))
    with pytest.raises(InvalidLetter, match="Kubernetes"):
        use_case.execute(job(), profile())


def test_fake_llm_that_invents_years_is_rejected():
    payload = json.loads(_honest_reply())
    payload["body"] = HONEST_BODY.replace(
        "I have 2 years of project work.", "I have 8 years of project work."
    )
    payload["claims"][1]["sentence"] = "I have 8 years of project work."
    use_case, _llm = _use_case(json.dumps(payload))
    with pytest.raises(InvalidLetter, match="8"):
        use_case.execute(job(), profile())


def test_fake_llm_that_invents_a_degree_is_rejected():
    payload = json.loads(_honest_reply())
    payload["body"] = HONEST_BODY.replace(
        "I hold a BSc Information Systems from Example University.",
        "I hold an MSc Computer Science from Example University.",
    )
    payload["claims"][3]["sentence"] = "I hold an MSc Computer Science from Example University."
    use_case, _llm = _use_case(json.dumps(payload))
    with pytest.raises(InvalidLetter, match="MSc"):
        use_case.execute(job(), profile())


def test_fake_llm_that_invents_a_company_is_rejected():
    payload = json.loads(_honest_reply())
    payload["body"] = HONEST_BODY.replace(
        "I built retail data pipelines at Example Labs Oy.",
        "I built retail data pipelines at Google.",
    )
    payload["claims"][2]["sentence"] = "I built retail data pipelines at Google."
    use_case, _llm = _use_case(json.dumps(payload))
    with pytest.raises(InvalidLetter, match="Google"):
        use_case.execute(job(), profile())


def test_fake_llm_that_points_a_quote_at_the_wrong_section_is_rejected():
    payload = json.loads(_honest_reply())
    payload["claims"][0]["cv_section_id"] = "cv-education-1"
    use_case, _llm = _use_case(json.dumps(payload))
    with pytest.raises(InvalidLetter, match="named CV section"):
        use_case.execute(job(), profile())


def test_fake_llm_that_hides_a_fabricated_sentence_from_the_claim_list_is_rejected():
    payload = json.loads(_honest_reply())
    payload["body"] = HONEST_BODY + " I led a team of 12 engineers at Amazon."
    payload["verified"] = True
    use_case, _llm = _use_case(json.dumps(payload))
    with pytest.raises(InvalidLetter, match="not a permitted template or declared claim"):
        use_case.execute(job(), profile())


def test_fake_llm_paraphrased_invention_is_rejected():
    payload = json.loads(_honest_reply())
    payload["body"] = HONEST_BODY.replace(
        "I have used Python, SQL and Airflow.",
        "I write scalable Python services for cloud platforms.",
    )
    payload["claims"][0]["sentence"] = "I write scalable Python services for cloud platforms."
    use_case, _llm = _use_case(json.dumps(payload))
    with pytest.raises(InvalidLetter, match="scalable"):
        use_case.execute(job(), profile())


def test_fake_llm_third_person_claim_is_rejected():
    payload = json.loads(_honest_reply())
    payload["body"] = HONEST_BODY + " The candidate has used Python, SQL and Airflow."
    payload["claims"].append(
        {
            "sentence": "The candidate has used Python, SQL and Airflow.",
            "cv_section_id": "cv-skills",
            "quote": "Python, SQL and Airflow",
        }
    )
    use_case, _llm = _use_case(json.dumps(payload))
    with pytest.raises(InvalidLetter, match="candidate"):
        use_case.execute(job(), profile())


def test_fake_llm_skill_outside_any_list_is_rejected():
    payload = json.loads(_honest_reply())
    payload["body"] = HONEST_BODY + " I have used Elixir."
    payload["claims"].append(
        {
            "sentence": "I have used Elixir.",
            "cv_section_id": "cv-skills",
            "quote": "Python, SQL and Airflow",
        }
    )
    use_case, _llm = _use_case(json.dumps(payload))
    with pytest.raises(InvalidLetter, match="Elixir"):
        use_case.execute(job(), profile())


def test_fake_llm_expert_python_is_rejected():
    payload = json.loads(_honest_reply())
    payload["body"] = HONEST_BODY.replace(
        "I have used Python, SQL and Airflow.",
        "I am an expert Python developer.",
    )
    payload["claims"][0]["sentence"] = "I am an expert Python developer."
    use_case, _llm = _use_case(json.dumps(payload))
    with pytest.raises(InvalidLetter, match="expert"):
        use_case.execute(job(), profile())
