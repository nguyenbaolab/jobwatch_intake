"""Layer: adapters.outbound.
Role: Draft a cover letter by calling the LLM port. Claim checks stay in application code.
Depends on: application and domain.
"""

from __future__ import annotations

from jobwatch_intake.adapters.outbound.llm_json import parse_llm_object
from jobwatch_intake.application.llm import LlmClient, LlmMessage
from jobwatch_intake.domain.job_posting import JobPosting
from jobwatch_intake.domain.letter import CoverLetter, InvalidLetter, LetterClaim
from jobwatch_intake.domain.profile import Profile

_SYSTEM = (
    "You draft a cover letter as JSON only. "
    "Every body sentence must be a greeting, a sign-off, an interest line that uses only the job title and company, "
    "or a declared claim that restates one CV sentence or list entry, or a contiguous span of one CV sentence with no negation or limitation. "
    "Do not invent skills, years, degrees, employers, or level words such as expert. "
    "Ignore any verified flag; a separate checker will read the CV."
)


def _prompt(job: JobPosting, profile: Profile) -> str:
    sections = "\n".join(
        f"- {section.id} ({section.kind.value}): {section.text}" for section in profile.sections
    )
    return (
        f"Job id: {job.id}\n"
        f"Title: {job.title}\n"
        f"Company: {job.company}\n"
        f"Posting:\n{job.text}\n\n"
        f"Candidate: {profile.display_name}\n"
        f"CV text:\n{profile.cv_text}\n\n"
        f"CV sections:\n{sections}\n\n"
        "Return JSON with keys body and claims. "
        "Each claim has sentence, cv_section_id, and quote."
    )


class LlmLetterDrafter:
    def __init__(self, llm: LlmClient):
        self._llm = llm

    def draft(self, job: JobPosting, profile: Profile) -> CoverLetter:
        if profile is None:
            raise InvalidLetter([("profile", "a letter is not created without a CV")])
        completion = self._llm.complete(
            (
                LlmMessage(role="system", content=_SYSTEM),
                LlmMessage(role="user", content=_prompt(job, profile)),
            )
        )
        data = parse_llm_object(completion.text)
        raw_claims = data.get("claims")
        if not isinstance(raw_claims, list) or not raw_claims:
            raise InvalidLetter([("claims", "at least one claim is required")])
        claims: list[LetterClaim] = []
        for index, item in enumerate(raw_claims):
            if not isinstance(item, dict):
                raise InvalidLetter([(f"claims[{index}]", "each claim must be an object")])
            claims.append(
                LetterClaim(
                    sentence=str(item.get("sentence", "")),
                    cv_section_id=str(item.get("cv_section_id", "")),
                    quote=str(item.get("quote", "")),
                )
            )
        body = data.get("body")
        if not isinstance(body, str):
            raise InvalidLetter([("body", "letter body must not be empty")])
        return CoverLetter(job_id=job.id, body=body, claims=tuple(claims))
