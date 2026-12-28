"""Layer: test.
Role: Check the job-summary value object.
Depends on: domain.
"""

import pytest

from jobwatch_intake.domain.summary import InvalidSummary, JobSummary


def test_summary_keeps_a_non_empty_string():
    summary = JobSummary(job_id="job-a1abfcca01d0", text="  Hybrid Python role in Helsinki.  ")
    assert summary.text == "Hybrid Python role in Helsinki."


def test_empty_summary_is_rejected():
    with pytest.raises(InvalidSummary, match="empty"):
        JobSummary(job_id="job-a1abfcca01d0", text="   ")
