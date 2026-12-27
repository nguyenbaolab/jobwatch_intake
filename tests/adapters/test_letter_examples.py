"""Layer: test.
Role: Check that the fictional letter and CV-suggestion examples stay consistent with the CV.
Depends on: application, domain, and example files.
"""

import json
from pathlib import Path

from jobwatch_intake.application.check_claims import StrictClaimChecker, uncovered_content_words
from jobwatch_intake.domain.letter import CoverLetter, LetterClaim
from tests.application.letter_fixtures import job, profile

ROOT = Path(__file__).resolve().parents[2]


def test_example_letter_claims_trace_to_the_example_cv():
    payload = json.loads((ROOT / "examples" / "letter-honest.json").read_text(encoding="utf-8"))
    letter = CoverLetter(
        job_id=payload["job_id"],
        body=payload["body"],
        claims=tuple(
            LetterClaim(
                sentence=item["sentence"],
                cv_section_id=item["cv_section_id"],
                quote=item["quote"],
            )
            for item in payload["claims"]
        ),
    )
    StrictClaimChecker().check(letter, profile(), job())
    for claim in letter.claims:
        assert claim.quote in profile().section(claim.cv_section_id).text


def test_example_cv_suggestion_before_matches_the_current_section():
    payload = json.loads((ROOT / "examples" / "cv-suggestions.json").read_text(encoding="utf-8"))
    suggestion = payload["suggestions"][0]
    section = profile().section(suggestion["section_id"])
    assert suggestion["before"] == section.text
    assert suggestion["after"] != suggestion["before"]
    assert uncovered_content_words(suggestion["after"], section.text) == ()
