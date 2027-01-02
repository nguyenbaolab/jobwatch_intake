"""Layer: adapters.outbound.
Role: JSON shape of one saved posting.
Depends on: pydantic and domain.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from jobwatch_intake.domain.job_posting import JobPosting, Language


class StoredJobDTO(BaseModel):
    model_config = ConfigDict(extra="forbid", title="JobPosting")

    id: str
    source: str = Field(description="Source name, e.g. duunitori, company-site")
    url: Optional[str] = None
    language: Literal["fi", "en", "sv", "vi", "unknown"]
    title: str
    company: str
    location: Optional[str] = None
    published_at: Optional[date] = None
    deadline: Optional[date] = None
    text: str
    captured_at: datetime
    summary_only: bool = False
    salary: Optional[str] = None
    skills: list[str] = Field(default_factory=list)

    @classmethod
    def from_job(cls, job: JobPosting) -> StoredJobDTO:
        return cls(
            id=job.id,
            source=job.source,
            url=job.url,
            language=job.language.value,
            title=job.title,
            company=job.company,
            location=job.location,
            published_at=job.published_at,
            deadline=job.deadline,
            text=job.text,
            captured_at=job.captured_at,
            summary_only=job.summary_only,
            salary=job.salary,
            skills=list(job.skills),
        )

    def to_job(self) -> JobPosting:
        return JobPosting(
            id=self.id,
            source=self.source,
            url=self.url,
            language=Language(self.language),
            title=self.title,
            company=self.company,
            location=self.location,
            published_at=self.published_at,
            deadline=self.deadline,
            text=self.text,
            captured_at=self.captured_at,
            summary_only=self.summary_only,
            salary=self.salary,
            skills=tuple(self.skills),
        )
