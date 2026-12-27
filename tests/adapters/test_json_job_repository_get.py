"""Layer: test.
Role: Check that a saved posting can be read back by id.
Depends on: the outbound adapter and domain.
"""

from datetime import date, datetime, timezone
from pathlib import Path

from jobwatch_intake.adapters.outbound.json_job_repository import JsonJobRepository
from jobwatch_intake.domain.job_posting import JobPosting, Language


def test_get_returns_the_saved_posting(tmp_path: Path):
    job = JobPosting(
        id="job-a1abfcca01d0",
        source="board",
        url="https://example.invalid/jobs/1",
        language=Language.en,
        title="Junior Data Engineer",
        company="Example Analytics Oy",
        location="Helsinki",
        published_at=date(2026, 11, 18),
        deadline=date(2026, 12, 15),
        text="x" * 150,
        captured_at=datetime(2026, 11, 22, 16, 58, 6, tzinfo=timezone.utc),
    )
    repository = JsonJobRepository(tmp_path)
    repository.save(job)
    loaded = repository.get(job.id)
    assert loaded is not None
    assert loaded.title == job.title
    assert repository.get("job-ffffffffffff") is None
