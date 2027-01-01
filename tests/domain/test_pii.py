"""Layer: test.
Role: What the masking finds, what it leaves, and what it cannot find. All values are made up.
Depends on: domain.
"""

import pytest

from jobwatch_intake.domain.pii import redact


@pytest.mark.parametrize(
    ("text", "expected"),
    (
        ("write to anna.test+jobs@example.co.uk now", "write to [email] now"),
        ("call +358 40 123 4567 today", "call [phone] today"),
        ("call 040-123-4567.", "call [phone]."),
        ("call (09) 123 4567", "call [phone]"),
        ("id 131052-308T", "id [national-id]"),
        ("pay FI21 1234 5600 0007 85", "pay [iban]"),
        ("GET http://example.com/a?token=abc123", "GET http://example.com/a?[query]"),
        ("http://user:secretpw@example.com/x", "http://[credentials]@example.com/x"),
        ("Authorization: Bearer abcdef123456789", "Authorization: Bearer [token]"),
        (r"file C:\Users\anna\data\x.json", r"file C:\Users\[user]\data\x.json"),
        (r"'C:\\Users\\anna\\x'", r"'C:\\Users\\[user]\\x'"),
        ("file /home/anna/data", "file /home/[user]/data"),
    ),
)
def test_personal_data_is_masked(text, expected):
    assert redact(text) == expected


@pytest.mark.parametrize(
    "text",
    (
        "saved job-a1abfcca01d0 on 2027-01-01 12:30:05",
        "seconds 0.000123456, port 8765, 10000 characters",
        "2027-01-01T08:00:00+00:00",
        "app-6853aa58b5ff draft-6853aa58b5ff",
    ),
)
def test_ids_dates_and_numbers_are_left(text):
    assert redact(text) == text


def test_a_name_in_plain_words_is_not_found():
    """The known limit: a pattern cannot tell a name from another word."""
    assert redact("Anna Testinen, Example Street 1") == "Anna Testinen, Example Street 1"


@pytest.mark.parametrize(
    ("text", "expected"),
    (
        ("postgresql://app:secretpw@db.local/x", "postgresql://[credentials]@db.local/x"),
        ("key ghp_abcdefghijklmnopqrstuvwxyz0123456789", "key [token]"),
        ("key AKIAABCDEFGHIJKLMNOP", "key [token]"),
        ("DB_PASSWORD=hunter22 ok", "DB_PASSWORD=[secret] ok"),
        ('{"api_key": "abc123def"}', '{"api_key": "[secret]"}'),
        ("write to anna(at)example.com", "write to [email]"),
    ),
)
def test_more_secret_shapes_are_masked(text, expected):
    assert redact(text) == expected


def test_token_counts_are_not_secrets():
    assert redact("prompt_tokens=1200 completion_tokens: 30") == (
        "prompt_tokens=1200 completion_tokens: 30"
    )
