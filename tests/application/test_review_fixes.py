"""Layer: test.
Role: Reproduce the review must-fix and selected should-fix cases.
Depends on: application, adapters, and domain.
"""

from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from jobwatch_intake.adapters.outbound.fake_llm import FakeLlm
from jobwatch_intake.adapters.outbound.json_application_repository import JsonApplicationRepository
from jobwatch_intake.adapters.outbound.json_audit_log import JsonAuditLog
from jobwatch_intake.adapters.outbound.json_draft_repository import JsonDraftRepository
from jobwatch_intake.adapters.outbound.json_idempotency_store import JsonIdempotencyStore
from jobwatch_intake.adapters.outbound.json_job_repository import JsonJobRepository
from jobwatch_intake.adapters.outbound.json_profile_repository import JsonProfileRepository
from jobwatch_intake.adapters.outbound.json_review_repository import JsonReviewRepository
from jobwatch_intake.adapters.outbound.system_clock import SystemClock
from jobwatch_intake.application.assess_fit import score_fit
from jobwatch_intake.application.check_claims import StrictClaimChecker
from jobwatch_intake.application.prepare_review import PrepareReview
from jobwatch_intake.application.review import (
    ApproveFromReview,
    DisregardReview,
    MarkReviewShown,
    ReviewRefused,
)
from jobwatch_intake.application.summarize_job import InvalidSummaryOutput, parse_summary
from jobwatch_intake.application.tracker import ApproveSubmit, OpenApplication, UpdateApplication
from jobwatch_intake.domain.application import ApplicationStatus, InvalidApplication
from jobwatch_intake.domain.gold_label import LanguageNeed, Level, Requirement, WorkMode
from jobwatch_intake.domain.job_posting import JobPosting, Language
from jobwatch_intake.domain.letter import CoverLetter, InvalidLetter, LetterClaim
from jobwatch_intake.domain.profile import CvSection, Profile, SectionKind, SpokenLanguage
from jobwatch_intake.domain.scoring import Extraction
from tests.application.letter_fixtures import HONEST_BODY, JOB_ID, honest_letter, job, profile
from tests.review_setup import make_prepare, prepared, save_example_job

WHEN = datetime(2026, 11, 22, 16, 58, 6, tzinfo=timezone.utc)
FINNISH_TEXT = (
    "Etsimme ohjelmistokehittäjää tiimiimme Tampereelle.\n"
    "Tehtävä edellyttää suomen kielen taitoa.\n"
    "Työ on toimistolla Tampereella. Haku päättyy 10. joulukuuta 2026. "
    "Tarjoamme perehdytyksen ja mahdollisuuden työskennellä kokeneiden kollegoiden kanssa."
)


def _claim_letter(sentence: str, section_id: str, quote: str) -> CoverLetter:
    body = HONEST_BODY + " " + sentence
    return CoverLetter(
        job_id=JOB_ID,
        body=body,
        claims=honest_letter().claims
        + (LetterClaim(sentence=sentence, cv_section_id=section_id, quote=quote),),
    )


def test_non_ascii_and_symbol_claims_are_rejected():
    checker = StrictClaimChecker()
    cases = (
        ("I have Python and ＡＷＳ ｃｅｒｔｉｆｉｃａｔｉｏｎ.", "cv-skills", "Python"),
        ("I have Python 博士学位，十年管理经验.", "cv-skills", "Python"),
        ("I have Python и являюсь экспертом.", "cv-skills", "Python"),
        ("I have 2+ years of project work.", "cv-summary", "2 years of project work"),
        ("I have 2% of project work.", "cv-summary", "2 years of project work"),
    )
    for sentence, section_id, quote in cases:
        with pytest.raises(InvalidLetter):
            checker.check(_claim_letter(sentence, section_id, quote), profile(), job())


def test_dropped_negation_is_rejected():
    negated = Profile(
        id="profile-fake-ada",
        display_name="Ada Example",
        skills=("python", "sql", "airflow"),
        languages=(SpokenLanguage(name="english", level=Level.good),),
        years_experience=2,
        location="Helsinki",
        sections=(
            CvSection(
                id="cv-skills",
                kind=SectionKind.skill,
                title="Skills",
                text="I have not used Kubernetes in production, but I have used Python.",
            ),
        ),
        cv_text=(
            "Ada Example, Helsinki. I have not used Kubernetes in production, but I have used Python. "
            "This fictional CV is long enough to pass the profile length rule."
        ),
    )
    letter = CoverLetter(
        job_id=JOB_ID,
        body="Dear hiring team,\n\nI have used Kubernetes in production.\n\nThank you.",
        claims=(
            LetterClaim(
                sentence="I have used Kubernetes in production.",
                cv_section_id="cv-skills",
                quote="Kubernetes in production",
            ),
        ),
    )
    with pytest.raises(InvalidLetter):
        StrictClaimChecker().check(letter, negated, job())


def test_summary_keeps_nodejs_and_counts_real_sentences():
    kept = parse_summary(
        "The company is hiring. The role uses Node.js daily. The work is hybrid in Helsinki."
    )
    assert "Node.js" in kept
    assert "Node. js" not in kept
    with pytest.raises(InvalidSummaryOutput, match="got 2"):
        parse_summary("Node.js role. Apply soon.")
    five = (
        "The team builds .NET services. The budget is 3.5k per month. "
        "The role is hybrid. English is required. Apply in December."
    )
    assert parse_summary(five) == five


def test_fit_quotes_use_word_boundaries_and_do_not_invent_a_prefix():
    posting = JobPosting(
        id="job-aaaaaaaaaaaa",
        source="example-board",
        url="https://example.invalid/jobs/fi",
        language=Language.fi,
        title="Ohjelmistokehittäjä",
        company="Example Oy",
        location="Tampere",
        published_at=date(2026, 11, 16),
        deadline=date(2026, 12, 10),
        text=FINNISH_TEXT,
        captured_at=WHEN,
    )
    extraction = Extraction(
        job_id=posting.id,
        skills_required=("r",),
        finnish=LanguageNeed(Requirement.required, Level.fluent),
        english=LanguageNeed(Requirement.not_mentioned, Level.unspecified),
        experience_years_min=1,
        city="Tampere",
        work_mode=WorkMode.onsite,
    )
    assessment = score_fit(posting, profile(), extraction)
    quotes = [reason.quote for reason in assessment.reasons]
    assert "r" not in quotes
    assert all(quote in posting.text for quote in quotes)
    assert all(quote != FINNISH_TEXT[:40].strip() for quote in quotes)
    language_reasons = [
        reason
        for reason in assessment.reasons
        if "required language is missing" in reason.statement.lower()
    ]
    assert language_reasons
    assert language_reasons[0].quote == "Tehtävä edellyttää suomen kielen taitoa."
    assert language_reasons[0].quote != "Tampere"
    assert "Tampere" not in language_reasons[0].quote


def test_prepare_does_not_overwrite_a_submitted_draft(tmp_path: Path):
    application_id = prepared(tmp_path)
    reviews = JsonReviewRepository(tmp_path / "reviews")
    MarkReviewShown(reviews, SystemClock()).execute(application_id)
    ApproveFromReview(
        reviews,
        JsonApplicationRepository(tmp_path / "applications"),
        JsonIdempotencyStore(tmp_path / "idempotency.json"),
        SystemClock(),
        jobs=JsonJobRepository(tmp_path / "jobs"),
        profiles=JsonProfileRepository(tmp_path / "profile.json"),
        audit=JsonAuditLog(tmp_path / "audit.jsonl"),
    ).execute(application_id, "key-submit")
    draft_before = JsonDraftRepository(tmp_path / "drafts").get("draft-" + application_id[4:])
    packet_before = reviews.get(application_id)
    assert draft_before is not None and packet_before is not None
    reused = make_prepare(tmp_path).execute(packet_before.job_id)
    draft_after = JsonDraftRepository(tmp_path / "drafts").get(draft_before.id)
    packet_after = reviews.get(application_id)
    stored = JsonApplicationRepository(tmp_path / "applications").get(application_id)
    assert reused.application_id == application_id
    assert draft_after is not None and packet_after is not None and stored is not None
    assert stored.status == ApplicationStatus.submitted
    assert draft_after.saved_at == draft_before.saved_at
    assert packet_after.prepared_at == packet_before.prepared_at
    assert packet_after.letter.body == packet_before.letter.body


def test_approve_reruns_the_claim_checker(tmp_path: Path):
    application_id = prepared(tmp_path)
    profile_path = tmp_path / "profile.json"
    payload = profile_path.read_text(encoding="utf-8")
    profile_path.write_text(payload.replace("cv-skills", "cv-skills-removed"), encoding="utf-8")
    reviews = JsonReviewRepository(tmp_path / "reviews")
    MarkReviewShown(reviews, SystemClock()).execute(application_id)
    approve = ApproveFromReview(
        reviews,
        JsonApplicationRepository(tmp_path / "applications"),
        JsonIdempotencyStore(tmp_path / "idempotency.json"),
        SystemClock(),
        jobs=JsonJobRepository(tmp_path / "jobs"),
        profiles=JsonProfileRepository(tmp_path / "profile.json"),
    )
    with pytest.raises(Exception):
        approve.execute(application_id, "key-submit")
    stored = JsonApplicationRepository(tmp_path / "applications").get(application_id)
    assert stored is not None
    assert stored.status == ApplicationStatus.draft


def test_disregard_is_refused_after_submitted(tmp_path: Path):
    application_id = prepared(tmp_path)
    reviews = JsonReviewRepository(tmp_path / "reviews")
    applications = JsonApplicationRepository(tmp_path / "applications")
    MarkReviewShown(reviews, SystemClock()).execute(application_id)
    ApproveFromReview(
        reviews,
        applications,
        JsonIdempotencyStore(tmp_path / "idempotency.json"),
        SystemClock(),
        jobs=JsonJobRepository(tmp_path / "jobs"),
        profiles=JsonProfileRepository(tmp_path / "profile.json"),
    ).execute(application_id, "key-submit")
    with pytest.raises(ReviewRefused):
        DisregardReview(reviews, SystemClock(), applications).execute(application_id)
    packet = reviews.get(application_id)
    assert packet is not None
    assert packet.disregarded_at is None


def test_audit_log_appends_status_changes_without_cv_or_letter(tmp_path: Path):
    job_id = save_example_job(tmp_path)
    make_prepare(tmp_path).execute(job_id)
    application_id = JsonApplicationRepository(tmp_path / "applications").list_all()[0].id
    reviews = JsonReviewRepository(tmp_path / "reviews")
    MarkReviewShown(reviews, SystemClock()).execute(application_id)
    ApproveSubmit(
        JsonApplicationRepository(tmp_path / "applications"),
        JsonIdempotencyStore(tmp_path / "idempotency.json"),
        SystemClock(),
        JsonAuditLog(tmp_path / "audit.jsonl"),
    ).execute(application_id, "key-submit")
    UpdateApplication(
        JsonApplicationRepository(tmp_path / "applications"),
        JsonIdempotencyStore(tmp_path / "idempotency.json"),
        SystemClock(),
        JsonAuditLog(tmp_path / "audit.jsonl"),
    ).execute(application_id, "interview", "key-interview")
    ApproveSubmit(
        JsonApplicationRepository(tmp_path / "applications"),
        JsonIdempotencyStore(tmp_path / "idempotency.json"),
        SystemClock(),
        JsonAuditLog(tmp_path / "audit.jsonl"),
    ).execute(application_id, "key-submit")
    rows = JsonAuditLog(tmp_path / "audit.jsonl").list_all()
    assert [row.to_status for row in rows] == ["draft", "submitted", "interview"]
    raw = (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
    assert "Python" not in raw
    assert "Dear hiring team" not in raw
    first = raw.splitlines()[0]
    JsonAuditLog(tmp_path / "audit.jsonl").append(rows[0])
    assert (tmp_path / "audit.jsonl").read_text(encoding="utf-8").splitlines()[0] == first
