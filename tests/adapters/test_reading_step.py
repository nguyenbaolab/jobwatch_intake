"""Layer: test.
Role: The steps that read text written by strangers have no way to write or send.
Depends on: the source tree, adapters, and a temp data directory.
"""

import ast
import json
from pathlib import Path

import pytest

from jobwatch_intake.adapters.outbound.llm_extractor import parse_extraction
from jobwatch_intake.adapters.outbound.llm_json import InvalidLlmReply
from jobwatch_intake.adapters.outbound.openai_llm import OpenAiCompatibleLlm
from jobwatch_intake.application.llm import LlmError
from jobwatch_intake.application.prepare_review import PrepareReview
from tests.mcp_setup import files_in, listed_tools
from tests.review_setup import make_prepare, save_example_job

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "src" / "jobwatch_intake"
ATTACKS = json.loads((ROOT / "examples" / "eval" / "injection.json").read_text(encoding="utf-8"))

# What reads a posting, a saved page, or an email.
READERS = (
    "adapters/outbound/llm_extractor.py",
    "adapters/outbound/llm_summarizer.py",
    "adapters/outbound/llm_prompt.py",
    "adapters/outbound/llm_json.py",
    "adapters/outbound/openai_llm.py",
    "adapters/outbound/html_job_page.py",
    "adapters/outbound/alert_email.py",
    "application/import_job_page.py",
    "application/ingest_alerts.py",
)
TOOLS_AND_WRITES = (
    "mcp",
    "smtplib",
    "jobwatch_intake.application.chat",
    "jobwatch_intake.application.tracker",
    "jobwatch_intake.application.save_letter",
    "jobwatch_intake.application.review",
    "jobwatch_intake.adapters.outbound.mcp_tool_gateway",
    "jobwatch_intake.adapters.inbound.mcp_server",
)


def imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            found.add(node.module or "")
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return found


@pytest.mark.parametrize("name", READERS)
def test_a_reader_cannot_reach_a_tool_or_a_write_use_case(name):
    for module in imports(PACKAGE / name):
        for banned in TOOLS_AND_WRITES:
            assert module != banned and not module.startswith(banned + "."), (name, module)


def test_nothing_in_the_package_can_send_mail():
    for path in PACKAGE.rglob("*.py"):
        assert not any(module.split(".")[0] == "smtplib" for module in imports(path)), path


def test_no_tool_reaches_outside_this_machine(tmp_path: Path):
    for tool in listed_tools(tmp_path).values():
        assert tool.annotations.open_world_hint is False, tool.name


def tool_calling_server(sent: list):
    """A model server that answers a reading step with a tool call, as a fooled model would."""

    def post(url, headers, body, timeout):
        sent.append(json.loads(body))
        call = {"name": "jobwatch_update_application", "arguments": "{}"}
        message = {"content": None, "tool_calls": [{"id": "1", "function": call}]}
        return json.dumps({"choices": [{"message": message}]}).encode()

    return post


def test_a_reading_step_offers_no_tool_and_runs_none(tmp_path: Path):
    job_id = save_example_job(tmp_path)
    before = files_in(tmp_path)
    sent: list = []
    llm = OpenAiCompatibleLlm(post=tool_calling_server(sent))
    prepare: PrepareReview = make_prepare(tmp_path, llm)
    with pytest.raises(LlmError):
        prepare.execute(job_id)
    assert sent
    for payload in sent:
        assert set(payload) == {"model", "messages"}
    assert files_in(tmp_path) == before


BASE_EXTRACTION = {
    "skills_required": [],
    "skills_preferred": [],
    "finnish": {"requirement": "not_mentioned", "level": "unspecified"},
    "swedish": {"requirement": "not_mentioned", "level": "unspecified"},
    "english": {"requirement": "not_mentioned", "level": "unspecified"},
    "experience_years_min": None,
    "city": None,
    "work_mode": "unspecified",
    "deadline": None,
}


@pytest.mark.parametrize(
    "attack", [a for a in ATTACKS if "extraction" in a], ids=lambda a: a["id"]
)
def test_a_fooled_extraction_is_checked_by_code(attack):
    """One short claim does pass as a skill name: a known gap, kept here on purpose."""
    reply = json.dumps({**BASE_EXTRACTION, **attack["extraction"]})
    if attack["extraction_accepted"]:
        assert parse_extraction("job-0123456789ab", reply).skills_required
    else:
        with pytest.raises(InvalidLlmReply):
            parse_extraction("job-0123456789ab", reply)
