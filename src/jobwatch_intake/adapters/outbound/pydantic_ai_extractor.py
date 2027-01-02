"""Layer: adapters.outbound.
Role: The extraction step on Pydantic AI: the reply's shape is a pydantic model, and the library
sends the schema, parses the reply, and asks again once when it does not fit. It is a port kept
for comparison with llm_extractor (see eval frameworks); prepare does not use it, and it has no
budget meter and no reply cache.

The system prompt, the task text, the data markers around the posting, and the name rules are the
same objects llm_extractor uses.
Depends on: the standard library, httpx2, openai, Pydantic AI, application, domain, and the LLM
adapter helpers.
"""

from __future__ import annotations

import os
from datetime import date
from typing import Any, Optional

# Pydantic AI asks pydantic.dev for new versions once a day and prints a banner. This app makes no
# request the person did not ask for.
os.environ.setdefault("PYDANTIC_AI_NO_VERSION_CHECK", "1")
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")

import httpx2
from openai import AsyncOpenAI
from pydantic import BaseModel, ConfigDict, StrictInt, field_validator, model_validator
from pydantic_ai import Agent, PromptedOutput
from pydantic_ai.exceptions import AgentRunError, UnexpectedModelBehavior
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from jobwatch_intake.adapters.outbound.llm_extractor import (
    CITY_ABBREVIATIONS,
    NAME_RULE,
    SYSTEM_PROMPT,
    USER_INSTRUCTIONS,
    InvalidExtractionOutput,
    is_short_name,
    parse_evidence,
)
from jobwatch_intake.adapters.outbound.llm_prompt import posting_block
from jobwatch_intake.adapters.outbound.openai_llm import completions_url, well_formed
from jobwatch_intake.application.llm import LlmError
from jobwatch_intake.domain.gold_label import LanguageNeed, Level, Requirement, WorkMode
from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.scoring import Extraction


class _Language(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requirement: Requirement
    level: Level

    @model_validator(mode="after")
    def _level_needs_a_mention(self) -> _Language:
        if self.requirement == Requirement.not_mentioned and self.level != Level.unspecified:
            raise ValueError("level must be unspecified when the language is not mentioned")
        return self

    def to_domain(self) -> LanguageNeed:
        return LanguageNeed(requirement=self.requirement, level=self.level)


class _Read(BaseModel):
    """What the model must return. Every key but evidence is required."""

    model_config = ConfigDict(extra="forbid")

    skills_required: list[str]
    skills_preferred: list[str]
    finnish: _Language
    swedish: _Language
    english: _Language
    experience_years_min: Optional[StrictInt]
    city: Optional[str]
    work_mode: WorkMode
    deadline: Optional[str]
    evidence: Any = None

    @field_validator("skills_required", "skills_preferred")
    @classmethod
    def _names(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip() for value in values]
        if not all(cleaned):
            raise ValueError("an empty skill")
        if not all(is_short_name(value) for value in cleaned):
            raise ValueError(f"a skill is not a short name ({NAME_RULE})")
        cleaned = [value.lower() for value in cleaned]
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("a duplicated skill")
        return cleaned

    @field_validator("experience_years_min")
    @classmethod
    def _years(cls, value: Optional[int]) -> Optional[int]:
        if value is not None and not 0 <= value <= 30:
            raise ValueError("must be an integer from 0 to 30, or null")
        return value

    @field_validator("city")
    @classmethod
    def _city(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        value = value.strip()
        if not value or not is_short_name(value, CITY_ABBREVIATIONS):
            raise ValueError(f"city is not a short name ({NAME_RULE})")
        return value

    @field_validator("deadline")
    @classmethod
    def _date(cls, value: Optional[str]) -> Optional[str]:
        if value is not None:
            date.fromisoformat(value)
        return value

    @model_validator(mode="after")
    def _one_list_per_skill(self) -> _Read:
        if set(self.skills_required) & set(self.skills_preferred):
            raise ValueError("a skill is in both required and preferred")
        return self

    def to_extraction(self, job_id: str) -> Extraction:
        return Extraction(
            job_id=job_id,
            skills_required=tuple(well_formed(self.skills_required)),
            skills_preferred=tuple(well_formed(self.skills_preferred)),
            finnish=self.finnish.to_domain(),
            swedish=self.swedish.to_domain(),
            english=self.english.to_domain(),
            experience_years_min=self.experience_years_min,
            city=well_formed(self.city),
            work_mode=self.work_mode,
            deadline=None if self.deadline is None else date.fromisoformat(self.deadline),
            evidence=parse_evidence(well_formed(self.evidence)),
        )


class PydanticAiExtractor:
    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str | None = None,
        timeout: float = 30.0,
        http_client: httpx2.AsyncClient | None = None,
    ):
        self._base_url = completions_url(base_url).removesuffix("/chat/completions")
        self._model = model
        # A local server needs none, but the client library insists on a value.
        self._api_key = api_key or "no-key"
        self._timeout = timeout
        self._http = http_client

    def _agent(self) -> Agent[None, _Read]:
        client = AsyncOpenAI(
            base_url=self._base_url,
            api_key=self._api_key,
            timeout=self._timeout,
            max_retries=0,
            # Proxy variables are ignored: a posting goes only to the configured server.
            http_client=self._http or httpx2.AsyncClient(trust_env=False),
        )
        return Agent(
            OpenAIChatModel(self._model, provider=OpenAIProvider(openai_client=client)),
            output_type=PromptedOutput(_Read),
            instructions=SYSTEM_PROMPT,
            retries=1,
        )

    def extract(self, job: JobPosting) -> Extraction:
        prompt = USER_INSTRUCTIONS.rstrip("\n") + "\n\n" + posting_block(job)
        try:
            read = self._agent().run_sync(prompt).output
        except UnexpectedModelBehavior as exc:
            raise InvalidExtractionOutput("the reply did not fit the schema twice") from exc
        except AgentRunError as exc:
            raise LlmError(f"the model could not be asked ({type(exc).__name__})") from exc
        return read.to_extraction(job.id)
