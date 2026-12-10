"""0.13.1: what a review of the whole release found."""
from __future__ import annotations

import pytest

from skillmem import storage as S


def _cut(text: str, gone: str) -> str:
    out = S.scrub(text)
    assert gone not in out, out
    assert "redacted]" in out
    assert S.scrub(out) == out, "not idempotent"
    return out


# --------------------------------------------------------------------------- #
# the name in quotes: JSON, a Python dict, a hash rocket
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("text, gone", [
    ('{"password": "hunter2hunter"}', "hunter2hunter"),
    ("{'DB_PASSWORD': 'hunter2hunter'}", "hunter2hunter"),
    ('"client_secret": "GOCSPX-abc123"', "GOCSPX-abc123"),
    ('{"token":"abc123def456","n":1}', "abc123def456"),
    ("'api_key' => 'abcdef123456'", "abcdef123456"),
    ('"GITHUB_TOKEN" = "abc123def456"', "abc123def456"),
    ("password := hunter2hunter", "hunter2hunter"),
])
def test_a_quoted_name_is_a_name(text: str, gone: str):
    _cut(text, gone)


def test_a_quoted_name_keeps_its_quotes_and_what_follows():
    assert (S.scrub('{"user": "app", "password": "hunter2hunter", "port": 5432}')
            == '{"user": "app", "password": "[secret redacted]", "port": 5432}')


@pytest.mark.parametrize("text", [
    '{"tokens": 12345678, "max_tokens": 200000}',
    '{"sort_key": "created_at", "password_policy": "strict-mode"}',
    "a: password policy; b = token economy",
])
def test_quotes_do_not_make_a_name_secret(text: str):
    assert S.scrub(text) == text


def test_a_name_after_an_ordinary_one_is_still_seen():
    """`note: password=…` — the first name's value is not skipped over."""
    _cut("note: password=hunter2hunter", "hunter2hunter")
    _cut("a=token=abc123def456", "abc123def456")
