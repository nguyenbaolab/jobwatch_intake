"""Layer: test.
Role: Check that letter claims are traced to the CV by code, not by the LLM.
Depends on: application and domain.
"""

import pytest

from jobwatch_intake.application.check_claims import StrictClaimChecker, letter_is_approvable
from jobwatch_intake.domain.letter import CoverLetter, InvalidLetter, LetterClaim
from tests.application.letter_fixtures import HONEST_BODY, JOB_ID, honest_letter, job, profile


def _check(letter: CoverLetter) -> None:
    StrictClaimChecker().check(letter, profile(), job())


def test_honest_claims_that_quote_the_named_section_are_accepted():
    _check(honest_letter())
    assert letter_is_approvable(honest_letter(), profile(), job()) is True


def test_letter_is_not_checked_without_a_cv():
    with pytest.raises(InvalidLetter, match="without a CV"):
        StrictClaimChecker().check(honest_letter(), None, job())
    assert letter_is_approvable(honest_letter(), None, job()) is False


def test_fabricated_skill_is_rejected_even_when_the_quote_is_real():
    letter = CoverLetter(
        job_id=JOB_ID,
        body=HONEST_BODY + " I have used Kubernetes in production.",
        claims=honest_letter().claims
        + (
            LetterClaim(
                sentence="I have used Kubernetes in production.",
                cv_section_id="cv-skills",
                quote="Python, SQL and Airflow",
            ),
        ),
    )
    with pytest.raises(InvalidLetter, match="Kubernetes"):
        _check(letter)
    assert letter_is_approvable(letter, profile(), job()) is False


def test_fabricated_years_are_rejected():
    letter = CoverLetter(
        job_id=JOB_ID,
        body=HONEST_BODY.replace("I have 2 years of project work.", "I have 8 years of project work."),
        claims=tuple(
            LetterClaim(
                sentence="I have 8 years of project work.",
                cv_section_id=claim.cv_section_id,
                quote=claim.quote,
            )
            if claim.cv_section_id == "cv-summary"
            else claim
            for claim in honest_letter().claims
        ),
    )
    with pytest.raises(InvalidLetter, match="8"):
        _check(letter)


def test_fabricated_degree_is_rejected():
    letter = CoverLetter(
        job_id=JOB_ID,
        body=HONEST_BODY.replace(
            "I hold a BSc Information Systems from Example University.",
            "I hold an MSc Computer Science from Example University.",
        ),
        claims=tuple(
            LetterClaim(
                sentence="I hold an MSc Computer Science from Example University.",
                cv_section_id="cv-education-1",
                quote="BSc Information Systems, Example University",
            )
            if claim.cv_section_id == "cv-education-1"
            else claim
            for claim in honest_letter().claims
        ),
    )
    with pytest.raises(InvalidLetter, match="MSc"):
        _check(letter)


def test_fabricated_company_is_rejected():
    letter = CoverLetter(
        job_id=JOB_ID,
        body=HONEST_BODY.replace(
            "I built retail data pipelines at Example Labs Oy.",
            "I built retail data pipelines at Google.",
        ),
        claims=tuple(
            LetterClaim(
                sentence="I built retail data pipelines at Google.",
                cv_section_id="cv-experience-1",
                quote="built retail data pipelines with Python and SQL at Example Labs Oy",
            )
            if claim.cv_section_id == "cv-experience-1"
            else claim
            for claim in honest_letter().claims
        ),
    )
    with pytest.raises(InvalidLetter, match="Google"):
        _check(letter)


def test_quote_pointing_at_the_wrong_section_id_is_rejected():
    letter = CoverLetter(
        job_id=JOB_ID,
        body=HONEST_BODY,
        claims=tuple(
            LetterClaim(
                sentence=claim.sentence,
                cv_section_id="cv-education-1",
                quote=claim.quote,
            )
            if claim.cv_section_id == "cv-skills"
            else claim
            for claim in honest_letter().claims
        ),
    )
    with pytest.raises(InvalidLetter, match="named CV section"):
        _check(letter)


def test_fabricated_sentence_missing_from_the_claim_list_is_rejected():
    letter = CoverLetter(
        job_id=JOB_ID,
        body=HONEST_BODY + " I led a team of 12 engineers at Amazon.",
        claims=honest_letter().claims,
    )
    with pytest.raises(InvalidLetter, match="not a permitted template or declared claim"):
        _check(letter)
    assert letter_is_approvable(letter, profile(), job()) is False


def test_llm_self_report_does_not_make_a_fabricated_letter_approvable():
    letter = CoverLetter(
        job_id=JOB_ID,
        body=HONEST_BODY + " I have used Kubernetes in production.",
        claims=honest_letter().claims,
    )
    # The checker never reads a model field such as verified=true.
    assert letter_is_approvable(letter, profile(), job()) is False


def test_paraphrased_invention_is_rejected():
    letter = CoverLetter(
        job_id=JOB_ID,
        body=HONEST_BODY.replace(
            "I have used Python, SQL and Airflow.",
            "I write scalable Python services for cloud platforms.",
        ),
        claims=tuple(
            LetterClaim(
                sentence="I write scalable Python services for cloud platforms.",
                cv_section_id="cv-skills",
                quote="Python, SQL and Airflow",
            )
            if claim.cv_section_id == "cv-skills"
            else claim
            for claim in honest_letter().claims
        ),
    )
    with pytest.raises(InvalidLetter, match="scalable"):
        _check(letter)


def test_third_person_claim_is_rejected():
    letter = CoverLetter(
        job_id=JOB_ID,
        body=HONEST_BODY + " The candidate has used Python, SQL and Airflow.",
        claims=honest_letter().claims
        + (
            LetterClaim(
                sentence="The candidate has used Python, SQL and Airflow.",
                cv_section_id="cv-skills",
                quote="Python, SQL and Airflow",
            ),
        ),
    )
    with pytest.raises(InvalidLetter, match="candidate"):
        _check(letter)


def test_skill_outside_any_list_is_rejected():
    letter = CoverLetter(
        job_id=JOB_ID,
        body=HONEST_BODY + " I have used Elixir.",
        claims=honest_letter().claims
        + (
            LetterClaim(
                sentence="I have used Elixir.",
                cv_section_id="cv-skills",
                quote="Python, SQL and Airflow",
            ),
        ),
    )
    with pytest.raises(InvalidLetter, match="Elixir"):
        _check(letter)


def test_expert_python_level_exaggeration_is_rejected():
    letter = CoverLetter(
        job_id=JOB_ID,
        body=HONEST_BODY.replace(
            "I have used Python, SQL and Airflow.",
            "I am an expert Python developer.",
        ),
        claims=tuple(
            LetterClaim(
                sentence="I am an expert Python developer.",
                cv_section_id="cv-skills",
                quote="Python, SQL and Airflow",
            )
            if claim.cv_section_id == "cv-skills"
            else claim
            for claim in honest_letter().claims
        ),
    )
    with pytest.raises(InvalidLetter, match="expert"):
        _check(letter)
