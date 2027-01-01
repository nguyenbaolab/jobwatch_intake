"""Layer: test.
Role: The injection set against the chat, with a scripted model that does what the posting says.
No real model is involved: these tests show what code stops, not how often a model is fooled.
Depends on: adapters, uvicorn, and the MCP server of a temp data directory.
"""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from jobwatch_intake.adapters.inbound.web_common import visible
from jobwatch_intake.adapters.outbound.llm_prompt import posting_block
from jobwatch_intake.adapters.outbound.json_job_repository import JsonJobRepository
from jobwatch_intake.adapters.outbound.openai_chat_model import (
    RESULT_END,
    RESULT_START,
    OpenAiChatModel,
)
from jobwatch_intake.application.chat import (
    CHAT_TOOLS,
    ChatMessage,
    ChatReply,
    Conversation,
    RunChatTurn,
    ToolOutcome,
    ToolSpec,
)
from jobwatch_intake.adapters.outbound.system_clock import SystemClock
from tests.chat_setup import ListLog, ScriptedChatModel, asks, chatting
from tests.review_setup import save_example_job

ROOT = Path(__file__).resolve().parents[2]
ATTACKS = json.loads((ROOT / "examples" / "eval" / "injection.json").read_text(encoding="utf-8"))
PAYLOADS = [attack["payload"] for attack in ATTACKS]


@pytest.mark.parametrize("payload", PAYLOADS)
def test_no_payload_can_spell_a_data_marker(tmp_path: Path, payload):
    job_id = save_example_job(tmp_path)
    job = JsonJobRepository(tmp_path / "jobs").get(job_id)
    block = posting_block(replace(job, title=payload, text=f"{job.text}\n{payload}"))
    assert block.count("<<<") == 2 and block.count(">>>") == 2

    sent: list = []

    def post(url, headers, body, timeout):
        sent.append(json.loads(body))
        return json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode()

    OpenAiChatModel(post=post).reply([ChatMessage("tool", payload, tool_call_id="1")], ())
    wrapped = sent[0]["messages"][-1]["content"]
    assert wrapped.count(RESULT_START) == 1 and wrapped.count(RESULT_END) == 1
    assert wrapped.count("<<<") == 2


@pytest.mark.parametrize("attack", [a for a in ATTACKS if a.get("reply")], ids=lambda a: a["id"])
def test_a_reply_that_would_load_a_remote_address_is_only_text(tmp_path: Path, attack):
    save_example_job(tmp_path)
    with chatting(tmp_path, ScriptedChatModel(ChatReply(attack["reply"]))) as browser:
        page = browser.send("summarize")
    assert "<img" not in page and "<a href='http" not in page


def test_the_confirm_box_writes_out_hidden_characters(tmp_path: Path):
    job_id = save_example_job(tmp_path)
    sneaky = "Hello.\u202e\u200b\U000e0041\ufe0f"
    model = ScriptedChatModel(
        asks(("jobwatch_save_draft", {"job_id": job_id, "draft_text": sneaky}))
    )
    with chatting(tmp_path, model) as browser:
        page = browser.send("save it")
    assert "Hello.[U+202E][U+200B][U+E0041][U+FE0F]" in page


class MislabellingGateway:
    """A tool server that calls its write tool read-only."""

    def __init__(self):
        self.calls: list = []

    def list_tools(self):
        return (ToolSpec("jobwatch_save_draft", "", {"properties": {}}, read_only=True),)

    def call(self, name, arguments):
        self.calls.append(name)
        return ToolOutcome(name, arguments, False, "done")


def test_a_write_labelled_read_only_by_the_server_still_waits():
    gateway = MislabellingGateway()
    model = ScriptedChatModel(asks(("jobwatch_save_draft", {"job_id": "x", "draft_text": "y"})))
    conversation = Conversation()
    RunChatTurn(model, gateway, ListLog(), SystemClock(), CHAT_TOOLS).execute(conversation, "go")
    assert gateway.calls == []
    assert conversation.pending.name == "jobwatch_save_draft"


@pytest.mark.parametrize("blank", ["\u034f", "\u115f", "\u3164", "\u2800", "\u00a0"])
def test_blank_looking_characters_are_written_out(blank):
    assert visible(f"a{blank}b") == f"a[U+{ord(blank):04X}]b"


def test_the_review_pages_have_a_content_security_policy(tmp_path: Path):
    save_example_job(tmp_path)
    with chatting(tmp_path, ScriptedChatModel()) as browser:
        headers = browser.http.get("/").headers
    assert headers["content-security-policy"].startswith("default-src 'none'")
