"""Layer: test.
Role: The small local-file and HTTP guards: temp files, a damaged key file, and the model URL.
Depends on: adapters and the MCP test helpers.
"""

from pathlib import Path

import pytest

from jobwatch_intake.adapters.outbound.atomic_json import write_json
from jobwatch_intake.adapters.outbound.local_user_data import LocalFiles
from jobwatch_intake.adapters.outbound.openai_llm import default_poster
from jobwatch_intake.application.llm import LlmError
from tests.mcp_setup import refused
from tests.review_setup import save_example_job


def test_a_write_leaves_no_temp_file(tmp_path: Path):
    write_json(tmp_path / "a.json", {"a": 1})
    assert [path.name for path in tmp_path.iterdir()] == ["a.json"]


def test_temp_files_of_either_form_belong_to_the_user_data(tmp_path: Path):
    for name in ("profile.json.tmp", "profile.json.ab_12xyz.tmp", "profile.json.other"):
        (tmp_path / name).write_text("{}", encoding="utf-8")
    assert LocalFiles(tmp_path, own_cache=True).delete() == 2
    assert [path.name for path in tmp_path.iterdir()] == ["profile.json.other"]


@pytest.mark.parametrize("damaged", ("{not json", "[1, 2]"))
def test_a_damaged_key_file_stops_the_write_and_is_kept(tmp_path: Path, damaged: str):
    job_id = save_example_job(tmp_path)
    keys = tmp_path / "idempotency.json"
    keys.write_text(damaged, encoding="utf-8")
    message = refused(
        tmp_path,
        "jobwatch_save_draft",
        {"job_id": job_id, "draft_text": "Hello.", "idempotency_key": "k"},
    )
    assert "idempotency.json" in message and "Nothing was written" in message
    assert keys.read_text(encoding="utf-8") == damaged
    assert not list((tmp_path / "drafts").glob("*-text.json"))


@pytest.mark.parametrize("url", ("file:///etc/hosts", "ftp://127.0.0.1/x"))
def test_the_model_address_must_be_http(url: str):
    with pytest.raises(LlmError, match="http"):
        default_poster()(url, {}, b"", 1.0)
