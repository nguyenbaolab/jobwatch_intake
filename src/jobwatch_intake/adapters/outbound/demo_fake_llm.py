"""Layer: adapters.outbound.
Role: Scripted fake LLM for the one-command demo. It never opens a network connection.
Depends on: the standard library and application.
"""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

from jobwatch_intake.application.llm import LlmCompletion, LlmError, LlmMessage


def default_examples_dir() -> Path:
    repo = Path(__file__).resolve().parents[4]
    candidate = repo / "examples"
    if candidate.is_dir():
        return candidate
    return Path("examples")


class DemoFakeLlm:
    """Return fixture replies based on the system prompt of each pipeline step."""

    def __init__(self, examples_dir: Path | None = None, model: str = "fake-demo"):
        self._examples = examples_dir or default_examples_dir()
        self._model = model
        self.calls: list[tuple[LlmMessage, ...]] = []

    def complete(self, messages: Sequence[LlmMessage]) -> LlmCompletion:
        packed = tuple(messages)
        self.calls.append(packed)
        blob = "\n".join(item.content for item in packed).lower()
        if "you summarize one job posting" in blob:
            text = self._read("llm/summary-junior-data-engineer.txt")
        elif "you extract structured requirements" in blob:
            text = self._read("llm/extraction-junior-data-engineer.json")
        elif "you draft a cover letter" in blob:
            text = self._read("letter-honest.json")
        elif "you suggest cv edits" in blob:
            text = self._read("cv-suggestions.json")
        else:
            raise LlmError("demo fake LLM does not recognise this prompt")
        return LlmCompletion(text=text, model=self._model)

    def _read(self, relative: str) -> str:
        path = self._examples / relative
        if not path.is_file():
            raise LlmError(f"demo fixture {path} is missing")
        return path.read_text(encoding="utf-8")
