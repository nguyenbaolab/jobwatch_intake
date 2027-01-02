"""Layer: test.
Role: Scan the source with ast so the dependency rule between layers holds.
Depends on: the standard library.

domain and application use allow lists: anything not named here is refused, so a new third-party
package or a new outer module fails without anyone adding it to a ban list first.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
PACKAGE = SRC / "jobwatch_intake"
STDLIB = set(sys.stdlib_module_names) | {"__future__"}

# Standard-library modules that reach the network, a database, or another process.
IO_MODULES = frozenset(
    {
        "socket",
        "socketserver",
        "ssl",
        "urllib",
        "http",
        "ftplib",
        "smtplib",
        "poplib",
        "imaplib",
        "xmlrpc",
        "webbrowser",
        "sqlite3",
        "subprocess",
        "os",
        "asyncio",
        # Loads any module by name, which would pass every rule here.
        "importlib",
    }
)
IO_SUBMODULES = ("logging.handlers",)
# Builtins that import or run code by name.
FORBIDDEN_CALLS = frozenset({"__import__", "exec", "eval", "compile"})

INNER_LAYERS: dict[str, tuple[str, ...]] = {
    "domain": ("jobwatch_intake.domain",),
    "application": ("jobwatch_intake.domain", "jobwatch_intake.application"),
}

APPROVAL_NAME = "UserApproval"
APPROVAL_DEFINITION = "jobwatch_intake/domain/application.py"
APPROVAL_BUILDER = "jobwatch_intake/application/tracker.py"


def _python_files(folder: Path) -> list[Path]:
    return [path for path in folder.rglob("*.py") if "__pycache__" not in path.parts]


def _package_parts(path: Path) -> list[str] | None:
    try:
        relative = path.relative_to(SRC)
    except ValueError:
        return None
    return list(relative.with_suffix("").parts)[:-1]


def _imports_in(source: str, package: list[str] | None) -> list[str]:
    """Dotted names a module imports. from x import y counts as x.y, not as x."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                if package is None or node.level - 1 >= len(package):
                    raise AssertionError("relative import leaves the source package")
                base = list(package[: len(package) - (node.level - 1)])
                if node.module:
                    base.append(node.module)
                module = ".".join(base)
            else:
                module = node.module or ""
            found.extend(f"{module}.{alias.name}" for alias in node.names)
    return found


def _imported(path: Path) -> list[str]:
    return _imports_in(path.read_text(encoding="utf-8"), _package_parts(path))


def _within(module: str, prefix: str) -> bool:
    return module == prefix or module.startswith(prefix + ".")


def _refused(modules: list[str], layer: str) -> list[str]:
    refused: list[str] = []
    for module in modules:
        top = module.split(".", 1)[0]
        if top == "jobwatch_intake":
            if not any(_within(module, prefix) for prefix in INNER_LAYERS[layer]):
                refused.append(module)
        elif top not in STDLIB or top in IO_MODULES:
            refused.append(module)
        elif any(_within(module, banned) for banned in IO_SUBMODULES):
            refused.append(module)
    return refused


def refused_imports(source: str, layer: str) -> list[str]:
    """Imports an inner layer may not have, for a module that sits directly inside that layer."""
    return _refused(_imports_in(source, ["jobwatch_intake", layer]), layer)


def forbidden_calls(source: str) -> list[str]:
    """Bare names only, so a method such as re.compile is not refused."""
    return [
        node.func.id
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in FORBIDDEN_CALLS
    ]


def approval_uses(source: str) -> tuple[bool, bool]:
    """(mentions UserApproval, calls it). An import under another name still counts as a mention."""
    mentions = False
    calls = False
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom):
            mentions = mentions or any(alias.name == APPROVAL_NAME for alias in node.names)
        elif isinstance(node, ast.Name):
            mentions = mentions or node.id == APPROVAL_NAME
        elif isinstance(node, ast.Attribute):
            mentions = mentions or node.attr == APPROVAL_NAME
        elif isinstance(node, ast.Call):
            target = node.func
            name = getattr(target, "id", getattr(target, "attr", None))
            calls = calls or name == APPROVAL_NAME
    return mentions, calls


def _layer_offenders(layer: str) -> list[tuple[str, str]]:
    return [
        (path.relative_to(SRC).as_posix(), module)
        for path in _python_files(PACKAGE / layer)
        for module in _refused(_imported(path), layer)
    ]


def test_domain_imports_only_stdlib_and_domain():
    assert _layer_offenders("domain") == []


def test_application_imports_only_stdlib_domain_and_application():
    assert _layer_offenders("application") == []


@pytest.mark.parametrize("layer", ("domain", "application"))
@pytest.mark.parametrize(
    ("source", "refused"),
    (
        ("from jobwatch_intake import adapters", "jobwatch_intake.adapters"),
        ("from jobwatch_intake import composition", "jobwatch_intake.composition"),
        ("from .. import adapters", "jobwatch_intake.adapters"),
        ("import requests", "requests"),
        ("import fastapi", "fastapi"),
        ("import sqlite3", "sqlite3"),
    ),
)
def test_import_check_refuses_an_outward_import(layer, source, refused):
    assert refused_imports(source, layer) == [refused]


@pytest.mark.parametrize(
    "source",
    (
        "import socket",
        "import urllib.request",
        "from urllib import parse",
        "from http import client",
        "import subprocess",
        "import os",
        "import asyncio",
        "import importlib",
        "from importlib import import_module",
        "import logging.handlers",
        "from logging import handlers",
    ),
)
def test_import_check_refuses_io_modules(source):
    assert refused_imports(source, "domain")
    assert refused_imports(source, "application")


@pytest.mark.parametrize("layer", ("domain", "application"))
def test_inner_layers_do_not_import_or_run_code_by_name(layer):
    for path in _python_files(PACKAGE / layer):
        assert forbidden_calls(path.read_text(encoding="utf-8")) == [], path


@pytest.mark.parametrize("source", ("__import__('os')", "exec('x = 1')", "eval('1')"))
def test_call_check_refuses_code_by_name(source):
    assert forbidden_calls(source)
    assert forbidden_calls("re.compile('a')") == []


def test_import_check_refuses_a_lookalike_package_and_application_from_domain():
    assert refused_imports("import jobwatch_intake.domain_extras", "domain")
    assert refused_imports("from jobwatch_intake.application import ports", "domain")
    assert refused_imports("from ..application.ports import Clock", "domain")


def test_import_check_accepts_the_allowed_imports():
    source = (
        "from __future__ import annotations\n"
        "import re\n"
        "from dataclasses import dataclass\n"
        "from jobwatch_intake import domain\n"
        "from jobwatch_intake.domain.profile import Profile\n"
        "from . import letter\n"
    )
    assert refused_imports(source, "domain") == []
    assert refused_imports("from ..domain import profile\nfrom .ports import Clock\n", "application") == []


def test_only_tracker_builds_user_approval():
    builders: list[str] = []
    for path in _python_files(PACKAGE):
        name = path.relative_to(SRC).as_posix()
        mentions, calls = approval_uses(path.read_text(encoding="utf-8"))
        if calls:
            builders.append(name)
        if mentions:
            assert name in {APPROVAL_DEFINITION, APPROVAL_BUILDER}, name
    assert builders == [APPROVAL_BUILDER]


@pytest.mark.parametrize(
    "source",
    (
        "UserApproval(application_id='a', approved_at=now)",
        "application.UserApproval(application_id='a', approved_at=now)",
        "from jobwatch_intake.domain.application import UserApproval as Proof\nProof('a', now)",
    ),
)
def test_approval_check_sees_every_way_of_naming_it(source):
    mentions, _calls = approval_uses(source)
    assert mentions


def test_inbound_and_outbound_do_not_import_each_other():
    for path in _python_files(PACKAGE / "adapters" / "inbound"):
        for module in _imported(path):
            assert not _within(module, "jobwatch_intake.adapters.outbound"), (path, module)
    for path in _python_files(PACKAGE / "adapters" / "outbound"):
        for module in _imported(path):
            assert not _within(module, "jobwatch_intake.adapters.inbound"), (path, module)


LLM_SDKS = {"openai", "httpx", "anthropic", "litellm", "langchain"}


def test_domain_and_application_do_not_import_an_llm_sdk():
    for folder in (PACKAGE / "domain", PACKAGE / "application"):
        for path in _python_files(folder):
            for module in _imported(path):
                top = module.split(".", 1)[0]
                assert top not in LLM_SDKS, (path, module)
                assert top != "urllib", (path, module)


# Text that only belongs in a prompt. Prompts live in the model adapters.
PROMPT_PHRASES = ("you summarize", "you extract", "return json", "json object and nothing", "<<<")


def prompt_findings(source: str) -> list[str]:
    """String constants that read like a prompt, and any place that builds an LLM message."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            lowered = node.value.lower()
            found.extend(phrase for phrase in PROMPT_PHRASES if phrase in lowered)
        elif isinstance(node, ast.Call):
            name = getattr(node.func, "id", getattr(node.func, "attr", None))
            if name == "LlmMessage":
                found.append(name)
    return found


def test_application_has_no_prompt_text():
    offenders = {
        path.name: found
        for path in _python_files(PACKAGE / "application")
        if (found := prompt_findings(path.read_text(encoding="utf-8")))
    }
    assert offenders == {}


def test_prompt_check_sees_a_prompt_and_a_message():
    assert prompt_findings("SYSTEM = 'You extract requirements. Return JSON.'")
    assert prompt_findings("llm.LlmMessage(role='user', content=text)")


def test_only_main_imports_composition():
    offenders: list[tuple[Path, str]] = []
    for folder in (PACKAGE, ROOT / "tests", ROOT / "tools"):
        for path in _python_files(folder):
            if path.name == "__main__.py":
                continue
            for module in _imported(path):
                if _within(module, "jobwatch_intake.composition"):
                    offenders.append((path, module))
    assert offenders == []


AGENT_FRAMEWORKS = {"langgraph", "langchain_core", "pydantic_ai", "openai"}


def test_only_their_adapters_import_the_agent_frameworks():
    importers = {
        path.relative_to(PACKAGE).as_posix()
        for path in _python_files(PACKAGE)
        for module in _imported(path)
        if module.split(".", 1)[0] in AGENT_FRAMEWORKS
    }
    assert importers == {
        "adapters/outbound/langgraph_chat.py",
        "adapters/outbound/pydantic_ai_extractor.py",
    }


MCP_SDK = ("mcp", "mcp_types")


def test_only_the_mcp_adapters_import_the_mcp_sdk():
    importers = {
        path.relative_to(PACKAGE).as_posix()
        for path in _python_files(PACKAGE)
        for module in _imported(path)
        if module.split(".", 1)[0] in MCP_SDK
    }
    assert "adapters/inbound/mcp_server.py" in importers
    for name in importers:
        folder, _, filename = name.rpartition("/")
        assert folder.startswith("adapters/") and filename.startswith("mcp_"), name


# Everything the chat is made of. It may reach data only by calling tools over MCP.
CHAT_MODULES = (
    "application/chat.py",
    "adapters/inbound/chat_web.py",
    "adapters/outbound/mcp_tool_gateway.py",
    "adapters/outbound/demo_chat_model.py",
    "adapters/outbound/openai_chat_model.py",
    "adapters/outbound/json_chat_log.py",
    "application/chat_checkpoint.py",
    "adapters/outbound/metered_chat_model.py",
    "adapters/outbound/chat_turn_times.py",
    "adapters/outbound/langgraph_chat.py",
)
CHAT_MAY_IMPORT = (
    "jobwatch_intake.application.chat",
    "jobwatch_intake.domain.pii",
    "jobwatch_intake.application.llm",
    "jobwatch_intake.application.chat_checkpoint",
    # A pure check of a write's arguments against its schema.
    "jobwatch_intake.application.tool_arguments",
    # Budget and cost of the chat's model calls. It reads and writes no job data.
    "jobwatch_intake.application.usage",
    "jobwatch_intake.domain.usage",
    "jobwatch_intake.application.ports.Clock",
    "jobwatch_intake.adapters.inbound.web_common",
    "jobwatch_intake.adapters.outbound.openai_llm",
    "jobwatch_intake.adapters.outbound.llm_prompt",
)


def test_chat_does_not_call_write_use_cases_directly():
    for name in CHAT_MODULES:
        for module in _imported(PACKAGE / name):
            if module.split(".", 1)[0] != "jobwatch_intake":
                continue
            assert any(_within(module, allowed) for allowed in CHAT_MAY_IMPORT), (name, module)
    named_chat = {
        path.relative_to(PACKAGE).as_posix()
        for path in _python_files(PACKAGE)
        if "chat" in path.name
    }
    assert named_chat <= set(CHAT_MODULES)
