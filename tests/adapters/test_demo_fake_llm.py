"""Layer: test.
Role: The demo fake LLM returns the fixture for each pipeline prompt.
Depends on: adapters.
"""

from jobwatch_intake.adapters.outbound.demo_fake_llm import DemoFakeLlm
from jobwatch_intake.application.llm import LlmMessage
from tests.review_setup import EXAMPLES


def test_demo_fake_llm_routes_each_pipeline_step():
    llm = DemoFakeLlm(EXAMPLES)
    summary = llm.complete(
        (LlmMessage(role="system", content="You summarize one job posting for a candidate."),)
    )
    extraction = llm.complete(
        (LlmMessage(role="system", content="You extract structured requirements from one job posting."),)
    )
    assert "Example Analytics Oy" in summary.text
    assert "skills_required" in extraction.text
