"""Layer: test.
Role: submitted is set only after the review screen was shown, and only through ApproveFromReview.
Depends on: application and adapters.
"""

from pathlib import Path

import pytest

from jobwatch_intake.adapters.outbound.json_application_repository import JsonApplicationRepository
from jobwatch_intake.adapters.outbound.json_idempotency_store import JsonIdempotencyStore
from jobwatch_intake.adapters.outbound.json_job_repository import JsonJobRepository
from jobwatch_intake.adapters.outbound.json_profile_repository import JsonProfileRepository
from jobwatch_intake.adapters.outbound.json_review_repository import JsonReviewRepository
from jobwatch_intake.adapters.outbound.system_clock import SystemClock
from jobwatch_intake.application.review import ApproveFromReview, MarkReviewShown, ReviewNotShown
from jobwatch_intake.application.tracker import UpdateApplication
from jobwatch_intake.domain.application import ApplicationStatus, SubmitRequiresUserApproval
from tests.review_setup import prepared


def test_status_stays_unsubmitted_until_the_button(tmp_path: Path):
    application_id = prepared(tmp_path)
    stored = JsonApplicationRepository(tmp_path / "applications").get(application_id)
    assert stored is not None
    assert stored.status == ApplicationStatus.draft


def test_submitted_requires_the_review_screen(tmp_path: Path):
    application_id = prepared(tmp_path)
    approve = ApproveFromReview(
        JsonReviewRepository(tmp_path / "reviews"),
        JsonApplicationRepository(tmp_path / "applications"),
        JsonIdempotencyStore(tmp_path / "idempotency.json"),
        SystemClock(),
        jobs=JsonJobRepository(tmp_path / "jobs"),
        profiles=JsonProfileRepository(tmp_path / "profile.json"),
    )
    with pytest.raises(ReviewNotShown):
        approve.execute(application_id, "key-submit")
    stored = JsonApplicationRepository(tmp_path / "applications").get(application_id)
    assert stored is not None
    assert stored.status == ApplicationStatus.draft


def test_button_sets_submitted_after_the_screen_was_shown(tmp_path: Path):
    application_id = prepared(tmp_path)
    reviews = JsonReviewRepository(tmp_path / "reviews")
    MarkReviewShown(reviews, SystemClock()).execute(application_id)
    result = ApproveFromReview(
        reviews,
        JsonApplicationRepository(tmp_path / "applications"),
        JsonIdempotencyStore(tmp_path / "idempotency.json"),
        SystemClock(),
        jobs=JsonJobRepository(tmp_path / "jobs"),
        profiles=JsonProfileRepository(tmp_path / "profile.json"),
    ).execute(application_id, "key-submit")
    assert result.status == "submitted"


def test_tracker_update_still_cannot_set_submitted(tmp_path: Path):
    application_id = prepared(tmp_path)
    update = UpdateApplication(
        JsonApplicationRepository(tmp_path / "applications"),
        JsonIdempotencyStore(tmp_path / "idempotency.json"),
        SystemClock(),
    )
    with pytest.raises(SubmitRequiresUserApproval):
        update.execute(application_id, "submitted", "key-other")
