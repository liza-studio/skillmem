"""0.13.1: a wider secret filter, the recap's child and its text, MCP hints."""
from __future__ import annotations

import time
from pathlib import Path

import pytest

from skillmem import storage as S
from tests import as_owner, owner_trusts


@pytest.fixture
def home(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SKILLMEM_HOME", str(tmp_path))
    monkeypatch.setenv("SKILLMEM_STATE_DIR", str(tmp_path / "state" / "skillmem"))
    monkeypatch.delenv("SKILLMEM_DB", raising=False)
    return tmp_path


def _conn(home: Path):
    conn = S.connect(home / "memory.db")
    S.init_schema(conn)
    return conn


# --------------------------------------------------------------------------- #
# H2: secrets
# --------------------------------------------------------------------------- #

# built at run time: a scanner reading this file finds no credential in it
_GH = "gh" + "p_" + "a1B2c3D4e5" * 4
_PAT = "github_" + "pat_" + "11ABCDEFG0" + "a1b2c3d4e5f6g7h8i9j0_K"
_SLACK = "xox" + "b-123456789012-abcdefABCDEF"
_HF = "h" + "f_" + "aBcDeFgHiJkLmNoPqRsTuVwXyZ012345"
_PEM_LINES = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7\nq8Zk1yT2\n"

CUT = [  # (text, what must be gone)
    ("GITHUB_TOKEN=abc123def456", "abc123def456"),
    ("export MY_TOKEN=abc123def456", "abc123def456"),
    ("CLIENT_SECRET=s3cr3tvalue", "s3cr3tvalue"),
    ("DB_PASSWORD=hunter2hunter", "hunter2hunter"),
    ("db_password: hunter2hunter", "hunter2hunter"),
    ("OPENAI_API_KEY=abcdef123456", "abcdef123456"),
    ("AWS_SECRET_ACCESS_KEY='wJalrXUtnFEMI/K7MDENG'", "wJalrXUtnFEMI"),
    ("curl -H 'Authorization: Bearer abcdef0123456789abcdef'", "abcdef0123456789abcdef"),
    ("Authorization: Basic QWxhZGRpbjpvcGVuIHNlc2FtZQ==", "QWxhZGRpbjpvcGVuIHNlc2FtZQ"),
    ("Authorization: a1b2c3d4e5f6g7h8", "a1b2c3d4e5f6g7h8"),
    ("header bearer abcdef0123456789abcdef here", "abcdef0123456789abcdef"),
    ("postgres://app:p4ssw0rd@db.internal:5432/x", "p4ssw0rd"),
    ("postgresql://app:p4ssw0rd@db/x", "p4ssw0rd"),
    ("mysql://root:p4ssw0rd@10.0.0.5/shop", "p4ssw0rd"),
    ("mongodb+srv://u:p4ssw0rd@cluster0.example.net", "p4ssw0rd"),
    ("redis://:p4ssw0rd@cache:6379/0", "p4ssw0rd"),
    ("amqp://guest:p4ssw0rd@mq:5672", "p4ssw0rd"),
    ("https://deploy:p4ssw0rd@git.example.org/r.git", "p4ssw0rd"),
    (f"token {_PAT} end", _PAT),
    (f"oauth {'gh' + 'o_' + 'a1B2c3D4e5' * 4}", "a1B2c3D4e5a1"),
    (f"server {'gh' + 's_' + 'a1B2c3D4e5' * 4}", "a1B2c3D4e5a1"),
    (f"slack {_SLACK}", _SLACK),
    (f"slack {'xox' + 'p-123456789012-abcdefABCDEF'}", "123456789012-abcdef"),
    (f"hub {_HF}", _HF),
    ("пароль: qwerty12345", "qwerty12345"),
    ("Пароль = qwerty12345", "qwerty12345"),
    ("password: qwerty12345", "qwerty12345"),
    ("mysql --password qwerty12345 -h db", "qwerty12345"),
    ("gh auth login --token abcdef123456", "abcdef123456"),
    ("tool --api-key abcdef123456", "abcdef123456"),
    # the window cut the block: BEGIN without END, END without BEGIN
    (f"key:\n-----BEGIN RSA PRIVATE KEY-----\n{_PEM_LINES}", "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC"),
    (f"{_PEM_LINES}-----END PRIVATE KEY-----\nafter", "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC"),
    (f"-----BEGIN OPENSSH PRIVATE KEY-----\n{_PEM_LINES}-----END OPENSSH PRIVATE KEY-----",
     "q8Zk1yT2"),
    # what 0.13.0 already cut
    (f"old {_GH}", _GH),
    ("AKIAIOSFODNN7EXAMPLE", "AKIAIOSFODNN7EXAMPLE"),
    ("sk-" + "abcdefghij0123456789ABCD", "abcdefghij0123456789"),
]

KEPT = [
    "tokens: 12345678",
    "max_tokens=12345678",
    "input tokens 51200, output tokens 1024",
    "commit 4f6ed76 and 4f6ed76a1b2c3d4e5f60718293a4b5c6d7e8f901",
    "session 1b9d6bcd-bbfd-4b2d-9b5d-ab8dfbbd4bed",
    "2026-12-10 17:32:33, 10.12.2026",
    "итого 2 876 тыс. руб., +4,8 млн, $1221.50",
    "ИНН 7707083893, ИНН 500100732259, ОГРН 1027700132195",
    "sort_key=created_at and primary_key=user_id",
    "Basic authentication is off; Basic troubleshooting steps",
    "Bearer of the internationalization news",
    "http://localhost:8080/path and https://example.org/a@b",
    "ssh work@10.0.0.5 and git@github.com:org/repo.git",
    "run with --token $GITHUB_TOKEN --password --stdin",
    "the secret of the token economy: password policy",
    "keyboard: monkey; passwordless login",
]


@pytest.mark.parametrize("text, gone", CUT)
def test_scrub_cuts(text: str, gone: str):
    out = S.scrub(text)
    assert gone not in out, out
    assert "redacted]" in out
    assert S.scrub(out) == out, "not idempotent"


@pytest.mark.parametrize("text", KEPT)
def test_scrub_keeps(text: str):
    assert S.scrub(text) == text


def test_scrub_keeps_the_name_and_what_follows():
    assert S.scrub("GITHUB_TOKEN=abc123def456 next") == "GITHUB_TOKEN=[secret redacted] next"
    assert (S.scrub("postgres://app:p4ssw0rd@db.internal:5432/x")
            == "postgres://app:[secret redacted]@db.internal:5432/x")
    assert S.scrub("a\npassword: qwerty12345\nb") == "a\npassword: [secret redacted]\nb"


@pytest.mark.parametrize("filler", [
    "a" * 300_000, "a_" * 150_000, "1 " * 150_000, "8 " * 150_000, "x@" * 150_000,
    "AAAA" * 75_000 + "=", "pass-" * 60_000, "://" * 100_000, "Bearer " * 40_000,
    "-----BEGIN PRIVATE KEY-----" + "A" * 300_000,
    ("QUJD" * 16 + "\n") * 4_600,
])
def test_scrub_time_is_linear_on_300_kb(filler: str):
    S.scrub(filler[:1000])      # the patterns are compiled
    t0 = time.perf_counter()
    S.scrub(filler[:150_000])
    half = time.perf_counter() - t0
    t0 = time.perf_counter()
    S.scrub(filler)
    whole = time.perf_counter() - t0
    assert whole < 2.0, f"{whole:.2f}s on {len(filler)} chars"
    # twice the input, about twice the time: not four times
    assert whole < max(0.2, half * 3.2), (half, whole)


def _stored_by_0_13(conn, monkeypatch, slug: str, body: str) -> S.MemoryItem:
    with monkeypatch.context() as m:
        m.setattr(S, "scrub", S._scrub_0_13)
        S.upsert(conn, S.MemoryItem(slug=slug, kind="feedback", title="deploy rule", body=body))
    owner_trusts(conn, slug)
    return S.get(conn, slug)


def test_a_record_stored_before_is_not_refiltered_and_keeps_its_approval(home, monkeypatch):
    """The same text given again (its file imported again, its own body sent
    back) is the same record under the wider filter: hash and approval stay."""
    conn = _conn(home)
    body = "deploy with GITHUB_TOKEN=abc123def456 from the vault"
    old = _stored_by_0_13(conn, monkeypatch, "old-rule", body)
    assert "abc123def456" in old.body and old.trusted_at is not None
    for given in (body, old.body):
        S.upsert(conn, S.MemoryItem(slug="old-rule", kind="feedback", title="deploy rule",
                                    body=given))
        now = S.get(conn, "old-rule")
        assert now.content_hash == old.content_hash and now.body == old.body
        assert now.trusted_at == old.trusted_at and now.updated_at == old.updated_at


def test_rewriting_an_old_record_filters_the_new_text(home, monkeypatch):
    """Other text is a rewrite, and what happens to the approval is what
    happened before 0.13.1. An approved record is the owner's: an agent's
    rewrite is refused and the record stays as stored, secret and approval
    included. The owner's rewrite goes through the wider filter whole and gets
    a new hash; the approval was of the old text and is gone until the owner
    approves the new one (`skillmem trust`), unless the surface itself approves."""
    conn = _conn(home)
    old = _stored_by_0_13(conn, monkeypatch, "old-rule",
                          "deploy with GITHUB_TOKEN=abc123def456 from the vault")
    new_body = "deploy with GITHUB_TOKEN=abc123def456 from the vault, then tag"

    def rewrite():
        S.upsert(conn, S.MemoryItem(slug="old-rule", kind="feedback", title="deploy rule",
                                    body=new_body), reason="add the tag step")

    with pytest.raises(S.SealedRecord):
        rewrite()
    kept = S.get(conn, "old-rule")
    assert kept.content_hash == old.content_hash and kept.trusted_at == old.trusted_at
    assert "abc123def456" in kept.body

    with as_owner():
        rewrite()
    now = S.get(conn, "old-rule")
    assert "abc123def456" not in now.body and "GITHUB_TOKEN=[secret redacted]" in now.body
    assert now.content_hash != old.content_hash
    assert now.trusted_at is None


def test_rewriting_an_unapproved_old_record_filters_the_new_text(home, monkeypatch):
    conn = _conn(home)
    with monkeypatch.context() as m:
        m.setattr(S, "scrub", S._scrub_0_13)
        S.upsert(conn, S.MemoryItem(slug="old-note", kind="note", title="t",
                                    body="GITHUB_TOKEN=abc123def456"))
    with pytest.raises(S.MemoryConflict):       # other text, no reason
        S.upsert(conn, S.MemoryItem(slug="old-note", kind="note", title="t",
                                    body="GITHUB_TOKEN=abc123def456 and more"))
    S.upsert(conn, S.MemoryItem(slug="old-note", kind="note", title="t",
                                body="GITHUB_TOKEN=abc123def456 and more"), reason="more")
    assert S.get(conn, "old-note").body == "GITHUB_TOKEN=[secret redacted] and more"


def test_a_new_record_is_stored_filtered(home):
    conn = _conn(home)
    S.upsert(conn, S.MemoryItem(slug="fresh", kind="note", title="db url",
                                body="use postgres://app:p4ssw0rd@db.internal/x"))
    assert S.get(conn, "fresh").body == "use postgres://app:[secret redacted]@db.internal/x"


# --------------------------------------------------------------------------- #
# H2: personal data (its own commit: revert it if it cuts what it should not)
# --------------------------------------------------------------------------- #

def _luhn_digit(head: str) -> str:
    total = sum(n if i % 2 else (n * 2 - 9 if n > 4 else n * 2)
                for i, n in enumerate(int(c) for c in reversed(head)))
    return str(-total % 10)


def _card_number(head: str) -> str:
    return head + _luhn_digit(head)


def _ogrn_like(first: str, length: int) -> str:
    """Digits valid both as an OGRN (13) or OGRNIP (15) and by Luhn."""
    for n in range(10_000):
        head = f"{first}{n:0{length - 2}d}"
        number = head + str(int(head) % (length - 2) % 10)
        if _luhn_digit(number[:-1]) == number[-1]:
            return number
    raise AssertionError("none found")


_VISA = _card_number("411111111111111")            # 4111 1111 1111 1111
_MIR = _card_number("220012345678901")
_AMEX = _card_number("37828224631000")

PERSONAL_CUT = [
    ("write to ivan.petrov@example.com today", "ivan.petrov@example.com", "[email redacted]"),
    ("почта: Info+tenders@new-company.ru.", "Info+tenders@new-company.ru", "[email redacted]"),
    ("<a@b.io>", "a@b.io", "[email redacted]"),
    ("call +7 (999) 123-45-67 after six", "+7 (999) 123-45-67", "[phone redacted]"),
    ("тел. +79991234567", "+79991234567", "[phone redacted]"),
    ("тел. 8 (999) 123-45-67", "8 (999) 123-45-67", "[phone redacted]"),
    ("тел. 89991234567.", "89991234567", "[phone redacted]"),
    ("tg +351 963 599 550", "+351 963 599 550", "[phone redacted]"),
    ("us +1-202-555-0143", "+1-202-555-0143", "[phone redacted]"),
    (f"карта {_VISA}", _VISA, "[card redacted]"),
    (f"карта {_VISA[:4]} {_VISA[4:8]} {_VISA[8:12]} {_VISA[12:]}", _VISA[4:8] + " " + _VISA[8:12],
     "[card redacted]"),
    (f"card {_VISA[:4]}-{_VISA[4:8]}-{_VISA[8:12]}-{_VISA[12:]}", _VISA[12:], "[card redacted]"),
    (f"мир {_MIR}", _MIR, "[card redacted]"),
    (f"amex {_AMEX}", _AMEX, "[card redacted]"),
]

# What a working memory is full of. None of it is personal data by this filter.
PERSONAL_KEPT = [
    "tokens: 12345678",
    "ИНН 7707083893, ИНН 500100732259, КПП 770701001, БИК 044525225",
    "ОГРН 1027700132195, ОГРНИП 304500116000157",
    f"ОГРН {_ogrn_like('5', 13)} и ОГРНИП {_ogrn_like('3', 15)}",     # these pass Luhn too
    "р/с 40702810400000012345, к/с 30101810400000000225",
    "р/с 4070 2810 4000 0001 2345",
    "итого 2 876 тыс. руб., +4,8 млн, 1 234 567,89 руб., $1221.50, +2 876 000 руб.",
    "оборот 4 500 000 000 руб. и 12 000 000 000 токенов",
    "chat id -1001234567890, user id 5123456789, bot 123456789",
    "203.0.113.23, 127.0.0.1:8080, 192.168.0.1, 198.51.100.0/24",
    "2026-12-10 17:32:33, 10.12.2026, 20261210173233, 1796496407909",
    "commit 4f6ed76a1b2c3d4e5f60718293a4b5c6d7e8f901, session 1b9d6bcd-bbfd-4b2d-9b5d-ab8dfbbd4bed",
    "id 12345678-1234-1234-1234-123456789012",
    "ssh work@build-host, root@203.0.113.23, git@github.com:org/repo.git",
    "icon logo@2x.png, pip install pkg@1.2.3, @pytest.mark.parametrize, npm i @scope/pkg@4.5.6",
    "v0.13.1, 3265 passed, 8 skipped, 484.41s, 8 800 рублей, 8 999 руб.",
    "версия 8.12.345.67.89 и +4,7 п. п.",
]


@pytest.mark.parametrize("text, gone, marker", PERSONAL_CUT)
def test_scrub_cuts_personal_data(text: str, gone: str, marker: str):
    out = S.scrub(text)
    assert gone not in out and marker in out, out
    assert S.scrub(out) == out, "not idempotent"


@pytest.mark.parametrize("text", PERSONAL_KEPT)
def test_scrub_keeps_ordinary_numbers(text: str):
    assert S.scrub(text) == text


def test_a_card_is_decided_by_luhn_and_its_first_digits():
    wrong = _VISA[:-1] + str((int(_VISA[-1]) + 1) % 10)
    assert S.scrub(f"n {wrong}") == f"n {wrong}"                 # fails Luhn
    not_a_card = _card_number("111111111111111")                 # passes Luhn, starts with 1
    assert S.scrub(f"n {not_a_card}") == f"n {not_a_card}"
