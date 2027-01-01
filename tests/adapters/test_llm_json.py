"""Layer: test.
Role: Parse a JSON object from a model reply without calling the network.
Depends on: the outbound adapter and application.
"""

import pytest

from jobwatch_intake.adapters.outbound.llm_json import parse_llm_object
from jobwatch_intake.application.llm import LlmError


def test_json_wrapped_in_a_markdown_fence_is_read():
    assert parse_llm_object('```json\n{"a": 1}\n```') == {"a": 1}


@pytest.mark.parametrize("reply", ("not json", "[1, 2]", ""))
def test_reply_that_is_not_a_json_object_is_refused(reply):
    with pytest.raises(LlmError, match="JSON"):
        parse_llm_object(reply)


def test_escaped_lone_surrogates_are_replaced_after_parsing():
    parsed = parse_llm_object('{"city": "Es\\ud800poo", "skills": ["\\udfff"]}')
    assert parsed == {"city": "Es?poo", "skills": ["?"]}
