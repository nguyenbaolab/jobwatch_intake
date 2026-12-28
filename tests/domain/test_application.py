"""Layer: test.
Role: Check the application state machine and the submit rule.
Depends on: domain.
"""

from datetime import datetime, timezone

import pytest

from jobwatch_intake.domain.application import (
    Application,
    ApplicationStatus,
    IllegalTransition,
    SubmitRequiresUserApproval,
    UserApproval,
    make_application_id,
)

WHEN = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
LATER = datetime(2026, 12, 2, 10, 0, 0, tzinfo=timezone.utc)
JOB_ID = "job-a1abfcca01d0"


def _draft() -> Application:
    return Application.create(JOB_ID, WHEN)


def test_create_starts_as_draft_with_a_stable_id():
    application = _draft()
    assert application.status == ApplicationStatus.draft
    assert application.id == make_application_id(JOB_ID)
    assert application.job_id == JOB_ID


def test_change_status_cannot_set_submitted():
    with pytest.raises(SubmitRequiresUserApproval):
        _draft().change_status(ApplicationStatus.submitted, LATER)


def test_approve_submit_sets_submitted():
    application = _draft()
    approval = UserApproval(application_id=application.id, approved_at=LATER)
    submitted = application.approve_submit(approval, LATER)
    assert submitted.status == ApplicationStatus.submitted
    assert submitted.updated_at == LATER
    assert application.status == ApplicationStatus.draft


def test_approve_submit_rejects_a_foreign_approval():
    application = _draft()
    other = UserApproval(application_id="app-ffffffffffff", approved_at=LATER)
    with pytest.raises(SubmitRequiresUserApproval):
        application.approve_submit(other, LATER)


def test_tracker_can_move_submitted_to_interview():
    application = _draft()
    submitted = application.approve_submit(
        UserApproval(application_id=application.id, approved_at=LATER), LATER
    )
    interview = submitted.change_status(ApplicationStatus.interview, LATER)
    assert interview.status == ApplicationStatus.interview


def test_draft_cannot_jump_to_interview():
    with pytest.raises(IllegalTransition):
        _draft().change_status(ApplicationStatus.interview, LATER)


def test_approve_submit_from_interview_is_rejected():
    application = _draft()
    submitted = application.approve_submit(
        UserApproval(application_id=application.id, approved_at=LATER), LATER
    )
    interview = submitted.change_status(ApplicationStatus.interview, LATER)
    with pytest.raises(IllegalTransition):
        interview.approve_submit(
            UserApproval(application_id=interview.id, approved_at=LATER), LATER
        )
