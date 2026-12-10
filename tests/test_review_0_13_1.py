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


# --------------------------------------------------------------------------- #
# names: a prefix with no separator, camelCase, *_pass, lower-case *_key
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("text, gone", [
    ("PGPASSWORD=hunter2hunter psql -h db", "hunter2hunter"),
    ("MYSQL_PWD=hunter2hunter mysql", "hunter2hunter"),
    ("aws_secret_access_key = wJalrXUtnFEMIK7MDENG", "wJalrXUtnFEMIK7MDENG"),
    ("secret_key=abcdef123456", "abcdef123456"),
    ("private_key: abcdef123456", "abcdef123456"),
    ("access_key=abcdef123456", "abcdef123456"),
    ("signing-key: abcdef123456", "abcdef123456"),
    ("SMTP_PASS=hunter2hunter", "hunter2hunter"),
    ("DB_PASS=hunter2hunter", "hunter2hunter"),
    ("db_pass: hunter2hunter", "hunter2hunter"),
    ('"accessToken": "abc123def456"', "abc123def456"),
    ("clientSecret=abc123def456", "abc123def456"),
    ("apiKey: abc123def456", "abc123def456"),
    ("spring.datasource.password=hunter2hunter", "hunter2hunter"),
    ("x-api-key: abc123def456", "abc123def456"),
    ("dbpassword=hunter2hunter", "hunter2hunter"),
])
def test_scrub_cuts_by_name(text: str, gone: str):
    _cut(text, gone)


@pytest.mark.parametrize("text", [
    "sort_key=created_at and primary_key=user_id",
    "sortKey: created_at, partitionKey: tenant_id, cache_key=user:42:profile",
    "bypass=enabled-always, compass: north-east",
    "pass: 3428/3436, passed=3428/3436",
    "tokens: 12345678, max_tokens=12345678, tokenizer=cl100k_base",
    "passwordless: enabled, password_policy=strict-mode, token_count=12345678",
    "monkey: banana1, keyboard=qwerty-us, turkey: roasted",
    "secrets: vault-only, passwords: rotated-monthly",
])
def test_scrub_keeps_by_name(text: str):
    assert S.scrub(text) == text


def test_a_long_name_costs_no_more_than_a_short_one():
    import time
    for unit in ("pass_", "_key", "token", "aPassword", "secret-"):
        text = unit * (300_000 // len(unit))
        t0 = time.perf_counter()
        S.scrub(text)
        assert time.perf_counter() - t0 < 2.0, unit


# --------------------------------------------------------------------------- #
# `token: Bearer <key>` — the scheme's word is not the value
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("text, gone, out", [
    ("token: Bearer 9f8e7d6c5b4a39281706f5e4d3c2b1a0", "9f8e7d6c5b4a",
     "token: Bearer [secret redacted]"),
    ("secret: Basic QWxhZGRpbjpvcGVuIHNlc2FtZQ==", "QWxhZGRpbjpvcGVu",
     "secret: Basic [secret redacted]"),
    # too short and too plain for a credential met in prose; after a name it is one
    ("password: Bearer abcdefghijkl", "abcdefghijkl", "password: Bearer [secret redacted]"),
    ('{"token": "Bearer abcdefgh1234"}', "abcdefgh1234", '{"token": "Bearer [secret redacted]"}'),
    ("API_KEY=token abcdefgh1234 next", "abcdefgh1234", "API_KEY=token [secret redacted] next"),
    ("ACCESS_TOKEN=bearer\tabcdefgh1234", "abcdefgh1234", "ACCESS_TOKEN=bearer\t[secret redacted]"),
])
def test_a_scheme_word_after_a_name_is_not_the_secret(text: str, gone: str, out: str):
    assert _cut(text, gone) == out


def test_a_name_inside_what_was_cut_after_a_scheme_word_is_not_read_again():
    assert (S.scrub("token: Bearer password=hunter2hunter rest")
            == "token: Bearer [secret redacted] rest")


def test_what_0_13_0_cut_after_a_name_is_still_cut():
    for text, gone in [("password=hunter", "hunter"), ("x.token: abcdef", "abcdef"),
                       ("my-secret = 'abcdef'", "abcdef"), ("apikey:abcdef", "abcdef"),
                       ("access-token:\n  abcdef", "abcdef"), ("PWD=abcdef", "abcdef"),
                       ("a" * 150 + "-token=abcdef", "=abcdef")]:
        assert S._scrub_0_13(text) != text, text
        _cut(text, gone)


# --------------------------------------------------------------------------- #
# `Пароль: никогда не слать в чат` is a rule, not a password
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("text", [
    "Пароль: никогда не слать в чат",
    "пароль: только файлом на сервере",
    "Пароль: никогда — только файлом",
    "Пароль: никогда, только файлом",
    "Пароль: никогда; только файлом",
    "Пароль: никогда - только файлом",
    "пароль: никому. Только файлом на сервере",
    "Пароль: хранить (в keys/), в чат не слать",
    "ПАРОЛЬ: НИКОГДА не слать в чат",
    "password: always from the vault",
    "password: always from the vault, never in chat",
    "Password: never — only as a file on the server",
    "Secret: nothing leaves the machine",
    "token: передавать только файлом.",
    "secret: хранить в keys/",
    "- **Пароль:** хранить в keys/, пароль: никому не говорить",
    # the owner's decision of 10.12: a password made of plain words is not
    # told from a sentence — 0.13.0 cut the first word of these
    "password: correct horse battery staple",
    "wifi password: sunflower and login admin",
    "Password: Sunshine для стенда",
])
def test_prose_after_a_name_and_a_colon_is_kept(text: str):
    assert S.scrub(text) == text


@pytest.mark.parametrize("text, gone", [
    ("password: hunter", "hunter"),                      # nothing after it
    ("password: correcthorse\nuser: app", "correcthorse"),
    ("password: hunter # dev only", "hunter"),
    ("password: hunter2hunter then log in", "hunter2hunter"),
    ("пароль: qwerty12345 потом сменить", "qwerty12345"),
    ("password: TrOubadoR and more", "TrOubadoR"),        # not how a word is written
    ("password: correct-horse-battery-staple and more", "correct-horse"),
    ("PASSWORD=hunter psql -h db", "=hunter"),           # an assignment, not a sentence
    ("password = hunter and more", "hunter"),
    ('"password": "hunter and more"', '"hunter'),
    ("password: 'hunter and more'", "'hunter"),
    ("password: hunter 12345", "hunter"),
    ("пароль: солнышко", "солнышко"),
    ("пароль: солнышко\nлогин: app", "солнышко"),
    ("пароль: солнышко 12345", "солнышко"),
    ("пароль: Солнышко2026 потом сменить", "Солнышко2026"),
    ("пароль: сОлНышКо потом сменить", "сОлНышКо"),
    ("пароль = солнышко и ещё", "солнышко"),
    ("пароль: 'солнышко и ещё'", "'солнышко"),
])
def test_a_value_after_a_colon_is_still_cut(text: str, gone: str):
    _cut(text, gone)


def test_a_rule_about_passwords_is_stored_as_written(tmp_path, monkeypatch):
    monkeypatch.setenv("SKILLMEM_HOME", str(tmp_path))
    monkeypatch.setenv("SKILLMEM_STATE_DIR", str(tmp_path / "state" / "skillmem"))
    monkeypatch.delenv("SKILLMEM_DB", raising=False)
    conn = S.connect(tmp_path / "memory.db")
    S.init_schema(conn)
    body = "Пароль: никогда не слать в чат, только файлом на сервере."
    S.upsert(conn, S.MemoryItem(slug="no-passwords-in-chat", kind="feedback",
                                title="пароли", body=body))
    assert S.get(conn, "no-passwords-in-chat").body == body


# --------------------------------------------------------------------------- #
# the mechanical note's helper took the name of the one recall cuts lines with
# --------------------------------------------------------------------------- #

def test_recall_cuts_a_long_body_as_it_did_before_0_13_1(tmp_path, monkeypatch):
    import json

    from click.testing import CliRunner

    from skillmem import hooks as H
    from skillmem.cli import main as cli_main

    monkeypatch.setenv("SKILLMEM_HOME", str(tmp_path))
    monkeypatch.setenv("SKILLMEM_STATE_DIR", str(tmp_path / "state" / "skillmem"))
    monkeypatch.setenv("SKILLMEM_HOOK_LOG", str(tmp_path / "hooks.log"))
    monkeypatch.delenv("SKILLMEM_DB", raising=False)
    db = tmp_path / "memory.db"
    conn = S.connect(db)
    S.init_schema(conn)
    body = "деплой только через гейт " + " ".join(f"шаг{i:03d}" for i in range(120))
    S.upsert(conn, S.MemoryItem(slug="feedback-deploy-rules", kind="feedback",
                                title="Деплой только через deploy_gated.sh", body=body))
    conn.close()
    result = CliRunner().invoke(
        cli_main, ["--db", str(db), "hook", "auto-recall"], catch_exceptions=False,
        input=json.dumps({"prompt": "как правильно задеплоить хотфикс через гейт на прод",
                          "session_id": "sess-review-0131"}, ensure_ascii=False))
    assert result.exit_code == 0, result.output
    ctx = json.loads(result.output)["hookSpecificOutput"]["additionalContext"]
    assert body[:400] in ctx and body[:401] not in ctx      # 400 characters, as through 0.13.0
    assert "…" not in ctx
    assert H._one_line(None, 10) == ""                      # a row with no body is an empty line
    assert H._one_line("a  b\n c", 4) == "a b "


# --------------------------------------------------------------------------- #
# a reference to where the secret is kept is not the secret
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("text", [
    "client_secret: ${CLIENT_SECRET}",
    'api_token = os.environ["API_TOKEN"]',
    'password = os.getenv("DB_PASSWORD")',
    "apiKey: process.env.API_KEY",
    "password: !secret db_password",
    "GITHUB_TOKEN=$GITHUB_TOKEN gh pr list",
    "export DB_PASSWORD=$(cat /run/secrets/db)",
    "token: {{vault_token}}",
    'url = f"https://x/?token=${TOKEN}"',
])
def test_a_reference_is_kept(text: str):
    assert S.scrub(text) == text


@pytest.mark.parametrize("text, gone", [
    ("password=$ecret123", "$ecret123"),                 # not how a variable is named
    ("password: $2b$12$abcdefghijklmnopqrstuv", "abcdefghijklmnop"),
    ("TOKEN=${TOKEN:-abc123def456}", "abc123def456"),    # the default is a value
    ("password: os.environment7", "os.environment7"),
    ("token=!secretvalue1", "!secretvalue1"),
])
def test_a_value_that_only_begins_like_a_reference_is_cut(text: str, gone: str):
    _cut(text, gone)


def test_a_reference_with_a_tail_is_a_value():
    _cut("password=${PREFIX}hunter2hunter", "hunter2hunter")


# --------------------------------------------------------------------------- #
# Authorization: token <key>
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("text, out", [
    ("Authorization: token 9f8e7d6c5b4a39281706f5e4d3c2b1a09f8e7d6c",
     "Authorization: token [secret redacted]"),
    ('curl -H "Authorization: Token 9944b09199c62bcf9418ad846dd0e4bbdfc6ee4b" https://x',
     'curl -H "Authorization: Token [secret redacted]" https://x'),
    ("{'Authorization': 'token abc123def456'}", "{'Authorization': 'token [secret redacted]'}"),
])
def test_the_token_scheme_of_an_authorization_header_is_cut(text: str, out: str):
    assert S.scrub(text) == out
    assert S.scrub(out) == out


def test_authorization_token_in_a_sentence_is_kept():
    text = "Authorization: token required for every call"
    assert S.scrub(text) == text


# --------------------------------------------------------------------------- #
# SIGTERM while the recap's child is being started
# --------------------------------------------------------------------------- #

@pytest.mark.skipif(__import__("os").name == "nt", reason="process groups; a shell script")
def test_sigterm_while_the_child_is_being_started_takes_it_down(tmp_path, monkeypatch):
    """The signal comes after the child exists and before `_run_child` knows
    it: the hook must not die with the child left behind in a session of its
    own, and must not go on to wait for an answer."""
    import os
    import signal
    import subprocess

    from skillmem import hooks as H

    script = tmp_path / "claude"
    script.write_text("#!/bin/sh\nsleep 60\n", encoding="utf-8")
    script.chmod(0o755)
    started: list[subprocess.Popen] = []
    seen: list[object] = []
    real = subprocess.Popen

    def popen(*a, **kw):
        seen.append(signal.getsignal(signal.SIGTERM))
        proc = real(*a, **kw)
        started.append(proc)
        os.kill(os.getpid(), signal.SIGTERM)
        return proc

    # without the fix the signal finds this handler and the test fails, not the run
    mine = lambda *_: None      # noqa: E731
    before = signal.signal(signal.SIGTERM, mine)
    monkeypatch.setattr(H.subprocess, "Popen", popen)
    try:
        with pytest.raises(H._Terminated):
            H._run_child([str(script)], input=b"", timeout=3.0, env=dict(os.environ))
        assert seen and seen[0] is not mine, "the handler was not in place when the child started"
        (proc,) = started
        assert proc.returncode == -signal.SIGKILL
        assert not H._children
        assert signal.getsignal(signal.SIGTERM) is mine, "the handler was not put back"
    finally:
        signal.signal(signal.SIGTERM, before)
        for proc in started:
            if proc.poll() is None:
                proc.kill()


def test_a_child_that_cannot_be_started_leaves_the_handler_as_it_was(tmp_path):
    import os
    import signal

    from skillmem import hooks as H

    before = signal.getsignal(signal.SIGTERM)
    with pytest.raises(OSError):
        H._run_child([str(tmp_path / "no-such-claude")], input=b"", timeout=3.0,
                     env=dict(os.environ))
    assert signal.getsignal(signal.SIGTERM) is before
    assert not H._children


# --------------------------------------------------------------------------- #
# round 3. Half a PEM block takes the key's lines, not the prose next to them
# --------------------------------------------------------------------------- #

_BODY = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7"


@pytest.mark.parametrize("text, kept, gone", [
    ("Never deploy on Friday\nQUJDQUJD\n-----END PRIVATE KEY-----",
     ["Never deploy on Friday"], ["QUJDQUJD", "END PRIVATE"]),
    (f"Never deploy on Friday\n{_BODY}\nq8Zk1yT2\n-----END RSA PRIVATE KEY-----\nNever commit it",
     ["Never deploy on Friday\n", "\nNever commit it"], [_BODY, "q8Zk1yT2"]),
    (f"key:\n-----BEGIN PRIVATE KEY-----\n{_BODY}\nq8Zk1yT2\n\nThen restart nginx on 10.0.0.5",
     ["key:\n", "Then restart nginx on 10.0.0.5"], [_BODY, "q8Zk1yT2"]),
    # the block as JSON holds it: `\n` written out
    (f'"key": "{_BODY}\\nq8Zk1yT2\\n-----END PRIVATE KEY-----\\n", "user": "deploy"',
     ['"key": "', '", "user": "deploy"'], [_BODY, "q8Zk1yT2"]),
    (f'{{"key": "-----BEGIN PRIVATE KEY-----\\n{_BODY}\\nq8Zk1yT2',
     ['{"key": "'], [_BODY, "q8Zk1yT2"]),
    # an encrypted key's headers do not hide its lines
    (f"-----BEGIN RSA PRIVATE KEY-----\nProc-Type: 4,ENCRYPTED\n"
     f"DEK-Info: AES-128-CBC,0F1E2D3C4B5A69780F1E2D3C4B5A6978\n\n{_BODY}\nq8Zk1yT2",
     [], [_BODY, "q8Zk1yT2"]),
])
def test_half_a_pem_block_takes_only_the_keys_lines(text, kept, gone):
    out = S.scrub(text)
    for part in kept:
        assert part in out, out
    for part in gone:
        assert part not in out, out
    assert "[private-key redacted]" in out
    assert S.scrub(out) == out, "not idempotent"



# --------------------------------------------------------------------------- #
# round 3. `Authorization:` and a word is a sentence about the header
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("text", [
    "Authorization: required for every endpoint",
    "Authorization: optional",
    "Authorization: REQUIRED.",
    "authorization: Optional[str] = Header(None)",
    "Authorization: обязателен для всех запросов",
    "Authorization: ${AUTH_TOKEN}",
    'headers["Authorization"] = os.environ["AUTH"]',
    "token: Bearer ${TOKEN}",
    "secret: Basic overview of the plan",
    "Authorization: Bearer ${TOKEN}",
])
def test_a_word_after_authorization_is_kept(text: str):
    assert S.scrub(text) == text


@pytest.mark.parametrize("text, gone", [
    ("Authorization: abcdef123456", "abcdef123456"),
    ("Authorization: AbCdEfGhIjKl", "AbCdEfGhIjKl"),
    ("authorization = 9f8e7d6c5b4a3928", "9f8e7d6c5b4a3928"),
    ("Authorization: required9f8e7d6c", "required9f8e7d6c"),
    ("Authorization: Bearer abc123DEF456ghi789", "abc123DEF456ghi789"),
    ("token: Bearer abc123def456", "abc123def456"),
    ("secret: Basic dXNlcjpwYXNzd29yZA==", "dXNlcjpwYXNzd29yZA=="),
    ("token: Bearer ${TOKEN}abc123def456", "abc123def456"),
])
def test_a_credential_after_authorization_is_cut(text: str, gone: str):
    _cut(text, gone)


@pytest.mark.parametrize("filler", [
    "-----BEGIN PRIVATE KEY-----\n" * 11_000,
    "<private>" * 33_000,
    "-----END PRIVATE KEY-----\n" * 11_000,
    ("QUJD" * 16 + "\n") * 4_600 + "-----END PRIVATE KEY-----",
    "word " * 60_000 + "-----END PRIVATE KEY-----",
])
def test_blocks_never_closed_are_read_once(filler: str):
    """300 KB of openers with no closer took 12 s and 30 s: each opener
    looked for its closer to the end of the text."""
    import time
    S.scrub(filler[:1000])
    t0 = time.perf_counter()
    out = S.scrub(filler)
    assert time.perf_counter() - t0 < 2.0
    # a marker with no line of a key beside it is left (round 4)
    assert ("PRIVATE KEY-----" in out) == ("QUJD" not in filler and "<private>" not in filler)
    assert "QUJD" not in out


@pytest.mark.parametrize("text", [
    "a <private>one</private> b <private>two\nlines</private> c <private>open",
    "x -----BEGIN PRIVATE KEY-----\nQUJD\n-----END PRIVATE KEY----- y "
    "-----BEGIN EC PRIVATE KEY-----\nREVG\n-----END EC PRIVATE KEY----- z",
    "</private> then <private>a</private></private>",
    "-----END PRIVATE KEY----- -----BEGIN PRIVATE KEY-----\nQUJD\n-----END PRIVATE KEY-----",
])
def test_the_filter_of_0_13_reads_blocks_as_it_did(text: str):
    """Records stored through 0.13.0 are compared with it: not a character differs."""
    import re
    was = re.sub(r"<private>.*?</private>", "[private redacted]", text, flags=re.S)
    was = re.sub(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
                 "[private-key redacted]", was, flags=re.S)
    assert S._scrub_0_13(text) == was


# --------------------------------------------------------------------------- #
# round 4. After `Authorization:` a word is the whole value, not its beginning
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("text, gone", [
    ("Authorization: admin:Pa55w0rd", "Pa55w0rd"),
    ("Authorization: abcdefgh!9", "abcdefgh!9"),
    ("Authorization: abcdefgh:1234", "abcdefgh:1234"),
    ("Authorization: abcdefgh#1234567890", "1234567890"),
    ("Authorization: abcdefgh@example", "abcdefgh@example"),
    ("Authorization: Basic admin:Pa55w0rd", "Pa55w0rd"),
    ('{"Authorization": "Basic admin:Pa55w0rd"}', "Pa55w0rd"),
    ("Authorization: Bearer abcdefgh!9", "abcdefgh!9"),
])
def test_a_value_that_only_begins_with_a_word_is_cut(text: str, gone: str):
    _cut(text, gone)


@pytest.mark.parametrize("text", [
    "Authorization: required, see the docs",
    "Authorization: required; nothing else",
    "Authorization: обязателен.",
    "Authorization: Required!",
    "authorization: Optional[str]",
    "authorization: Dict[str, str]",
    "Authorization: Bearer {token}",
    "Authorization: Basic authentication is what the old endpoint takes",
    "Authorization: Bearer tokens expire in 30 minutes",
])
def test_a_whole_word_after_authorization_is_kept(text: str):
    assert S.scrub(text) == text


# --------------------------------------------------------------------------- #
# round 4. Half a PEM block is read by the line, not by the piece
# --------------------------------------------------------------------------- #

_B, _E = "-----BEGIN PRIVATE KEY-----", "-----END PRIVATE KEY-----"
_GROUPS = "MIIE vQIB ADAN Bgkq hkiG 9w0B AQEF AASC"


@pytest.mark.parametrize("text, kept, gone", [
    # a piece that reads as a word is still the key's between the key's lines
    (f"{_B}\nQUJD\nabcd\nq8Zk1yT2", [], ["QUJD", "abcd", "q8Zk1yT2"]),
    (f"{_B}\n{_BODY}\nabcd\n{_BODY}\nrest of the note.", ["rest of the note."], [_BODY, "abcd"]),
    (f"note\n{_BODY}\nabcd\n{_BODY}\nBgkq\n{_E}", [], [_BODY, "abcd", "Bgkq"]),
    (f"Never deploy on Friday\n{_BODY}\nBgkq\n{_E}", ["Never deploy on Friday\n"], [_BODY, "Bgkq"]),
    # a key written in groups
    (f"{_B}\n{_GROUPS}\n{_GROUPS}\nBgkq hkiG\nThen restart nginx.",
     ["Then restart nginx."], ["MIIE", "Bgkq", "hkiG", "AASC"]),
    (f"Never deploy on Friday\n{_GROUPS}\n{_GROUPS}\n{_E}", ["Never deploy on Friday\n"],
     ["MIIE", "Bgkq", "AASC"]),
    (f"{_B}\r\n{_BODY}\r\nabcd\r\nq8Zk1yT2\r\n", [], [_BODY, "abcd", "q8Zk1yT2"]),
    (f'{{"key": "{_B}\\n{_BODY}\\nabcd\\nq8Zk1yT2"}}', ['{"key": "', '"}'],
     [_BODY, "abcd", "q8Zk1yT2"]),
    (f'{{"key": "{_BODY}\\nabcd\\nq8Zk1yT2\\n{_E}"}}', ['{"key": "', '"}'],
     [_BODY, "abcd", "q8Zk1yT2"]),
    (f"{_B}\n{_GROUPS}\nabcd efgh ijkl mnop\nq8Zk 1yT2\n", [], ["MIIE", "efgh", "mnop", "q8Zk", "1yT2"]),
    # a key that touches a longer word is still a key
    (f"x_{_BODY}\n{_E}", ["x_"], [_BODY]),
    (f"{_B}\n{_BODY}_x", ["_x"], [_BODY]),
    # the lines of the key folded into one, and the note going on after them
    (f"{_B} {_BODY} {_BODY} q8Zk1yT2", [], [_BODY, "q8Zk1yT2"]),
    (f"{_B} {_BODY} then rotate it", [" then rotate it"], [_BODY]),
    # what stands beside the key is not the key
    (f"NEVER DEPLOY\nQUJD1234\n{_E}", ["NEVER DEPLOY\n"], ["QUJD1234"]),
    (f"commit 45bf766\n{_BODY}\n{_E}", ["commit 45bf766\n"], [_BODY]),
    (f"build_id9\n{_BODY}\n{_E}", ["build_id9\n"], [_BODY]),
    (f"Звонить +79161234567\n{_BODY}\n{_E}", ["Звонить +79161234567\n"], [_BODY]),
    (f"Порт 5432\n{_BODY}\n{_E}", ["Порт 5432\n"], [_BODY]),
])
def test_half_a_pem_block_is_read_by_the_line(text, kept, gone):
    out = S.scrub(text)
    for part in kept:
        assert part in out, out
    for part in gone:
        assert part not in out, out
    assert "[private-key redacted]" in out and "PRIVATE KEY-----" not in out
    assert S.scrub(out) == out, "not idempotent"


@pytest.mark.parametrize("text", [
    "The key starts with -----BEGIN OPENSSH PRIVATE KEY----- and lives in keys/ on the server.",
    "Look for the line -----END PRIVATE KEY----- at the bottom of id_rsa",
    "Порт 5432\n-----END PRIVATE KEY-----",
    "Счёт 40702810900000012345, релиз 2026-12-10\n-----END PRIVATE KEY-----",
    "Правило: ключ не выкладывать\n-----BEGIN PRIVATE KEY-----\nничего сюда не вставлять",
    "NEVER DEPLOY\n-----END PRIVATE KEY-----",
    "commit 45bf766\n-----END PRIVATE KEY-----",
    "build_id9\n-----END PRIVATE KEY-----",
    "Звонить +79161234567\n-----END PRIVATE KEY-----",
    "A key file ends with -----END PRIVATE KEY-----\nand begins with -----BEGIN PRIVATE KEY-----\n",
    "-----BEGIN PRIVATE KEY-----",
    "-----BEGIN PRIVATE KEY-----\nline one\nline two\nthe third",
    "word word word word\n-----END PRIVATE KEY-----",
    "use node v18a\n-----END PRIVATE KEY-----",
])
def test_a_pem_marker_with_no_key_beside_it_is_left(text: str):
    assert S.scrub(text) == text


def test_half_a_pem_block_of_300_kb_is_read_once():
    import time
    for text in [("word " * 12 + "\n") * 5_000 + _E, (_E + " abcd " * 4) * 6_000,
                 (_B + "\nabcd\n") * 9_000, _B + "\n" + ("abcd\n" * 60_000),
                 (_GROUPS + "\n") * 7_500 + _E, _B + "\\n" + (_BODY + "\\n") * 5_500]:
        started = time.monotonic()
        S.scrub(text)
        assert time.monotonic() - started < 2.0, text[:60]


# --------------------------------------------------------------------------- #
# round 5. The measure the filter is held to, as standing checks:
# (a) what 0.13.0 cut is cut; (b) the owner's rules are stored as written;
# and the time stays linear on the lines a hook may be handed
# --------------------------------------------------------------------------- #

_NAMES = ["password", "passwd", "pwd", "secret", "api_key", "api-key", "apikey", "token",
          "access_token", "Password", "TOKEN", "db-token", "x_secret", "my.pwd"]
_SEPS = [":", "=", " = ", ": ", " : ", ":\t", "= "]
_VALUES = ["hunter2hunter", "abcdef", "Bearer", "Basic", "token", "always", "correct", "aB3!xyz",
           "sk-abc", "p4ss", "S3cr3t!x", "никогда", "${TOKEN}", "os.environ", "[secret redacted]",
           "required", "Optional[str]", "x" * 30, "a-b-c-d-e", "(secret)", "hello.", "value:",
           "abc123def456", "ABCDEF", "Abcdef", "abcdefG"]
_GLUE = [" ", "\n", ", ", "; ", " from the vault", " horse battery", " abc123def456",
         ' "abc123def456"', "", "-", "_", ".", "a" * 201, "a" * 199 + "-", "Authorization: ",
         "Bearer ", "Basic ", "(", ")", "`", "**", "«", "»", "\t"]
_BEFORE = [" ", "\n", "\t", "(", "`", "«", "**", ", "]
_AFTER = [" ", "\n", ", ", "; ", ")", "`", "»", "**", ".", " from the vault", " horse battery",
          " abc123def456", ""]


def _random_assignments(seed: int, count: int):
    import random
    rnd = random.Random(seed)
    for _ in range(count):
        parts: list[str] = []
        for _ in range(rnd.randint(1, 3)):
            quote = rnd.choice(["", '"', "'"])
            parts += [rnd.choice(_GLUE), rnd.choice(_BEFORE) if parts else "", rnd.choice(_NAMES),
                      rnd.choice(_SEPS), quote, rnd.choice(_VALUES),
                      rnd.choice([quote, quote, quote, quote, ""]), rnd.choice(_AFTER)]
        yield "".join(parts)


def _left_by_the_new_filter(text: str) -> list[str]:
    """Values the filter of 0.13.0 replaced and the present one leaves. Not
    counted: a sentence after `name:` (the owner's decision), a reference to
    where the secret is kept, the scheme's word in `token: Bearer <key>`."""
    base, now, left = S._scrub_blocks_0_13(text), S.scrub(text), []
    for m in S._SECRET_ASSIGN.finditer(base):
        value = m[4]
        if value not in now or now.count(value) < text.count(value):
            continue
        if S._is_prose(m, base) or S._REFERENCE.match(value) or S._SCHEME_WORD.match(value):
            continue
        left.append(value)
    return left


def test_what_0_13_cut_is_cut_on_random_lines():
    bad = [(text, left) for text in _random_assignments(11, 40_000)
           if (left := _left_by_the_new_filter(text))]
    assert not bad, (len(bad), bad[:5])


@pytest.mark.parametrize("text, gone", [
    ('Authorization: password="hunter2hunter"', "hunter2hunter"),
    ("Authorization: access_token:\thunter2hunter", "hunter2hunter"),
    ("Authorization: token = 'abc123def456'", "abc123def456"),
    ("a" * 150 + "-token=abcdef", "abcdef"),
    ("a" * 200 + "-token=abcdef", "abcdef"),
    ("a" * 201 + "-token=abcdef", "abcdef"),
    ("a-" * 5000 + "password: hunter2hunter", "hunter2hunter"),
])
def test_what_0_13_cut_is_cut(text: str, gone: str):
    assert gone not in S._scrub_0_13(text)
    _cut(text, gone)


@pytest.mark.parametrize("text", [
    "**Authorization: required**",
    "`Authorization: required`",
    "(Authorization: required)",
    "_Authorization: required_",
    "«Authorization: обязателен»",
    "`authorization: Optional[str]`",
    "Authorization: Optional[access_token]",
    "Authorization: required(обязательно)",
    "Authorization: Basic base64(login:password)",
    "Authorization: required)",
    "Authorization: required*",
    "Authorization: required**.",
    "- **Authorization: Required!** — на каждом запросе",
    "Заголовок `Authorization: обязателен` — без него 401.",
    "Never log the header (`Authorization: Bearer ...`).",
    "token: Bearer `required` for every call",
])
def test_a_rule_about_the_header_is_stored_as_written_inside_markup(text: str):
    assert S.scrub(text) == text


@pytest.mark.parametrize("text, gone", [
    ("**Authorization: abc123def456**", "abc123def456"),
    ("`Authorization: admin:Pa55w0rd`", "Pa55w0rd"),
    ("(Authorization: Bearer abc123DEF456ghi789)", "abc123DEF456ghi789"),
    ("Authorization: admin(Pa55w0rd)", "Pa55w0rd"),
    ("Authorization: required)abc123", "abc123"),
    ("Authorization: abcdefgh**1234", "1234"),
])
def test_markup_around_a_credential_does_not_keep_it(text: str, gone: str):
    _cut(text, gone)


@pytest.mark.parametrize("make", [
    lambda n: "Authorization: x(" + "." * n + "1",
    lambda n: "token: Bearer x(" + "." * n + "1",
    lambda n: "Authorization: x" + "." * n + "1",
    lambda n: "Authorization: x" + "(" * n + "1",
    lambda n: "Authorization: x" + "[]" * (n // 2) + "1",
    lambda n: "Authorization: x" + ":" * n + "1",
    lambda n: "Authorization: x(" + ".:" * (n // 2),
    lambda n: "Authorization: required** " * (n // 26),
    lambda n: "a-" * (n // 2) + "token=abcdef",
    lambda n: "token-" * (n // 6),
    lambda n: "-----BEGIN PRIVATE KEY-----\n" + "Never\n" * (n // 6) + "q8Zk1yT2",
    lambda n: "q8Zk1yT2\n" + "share\n" * (n // 6) + "-----END PRIVATE KEY-----",
])
def test_scrub_time_is_linear_on_dots_brackets_and_colons(make):
    """`Authorization: x(` and 8000 dots took 0.2 s and four times that for
    each doubling: a dot was in two classes that stood side by side."""
    import time
    S.scrub(make(1000))

    def best(n: int) -> float:
        times = []
        for _ in range(3):
            t0 = time.perf_counter()
            S.scrub(make(n))
            times.append(time.perf_counter() - t0)
        return min(times)

    half, whole = best(150_000), best(300_000)
    assert whole < 2.0, f"{whole:.2f}s"
    assert whole < max(0.2, half * 3.2), (half, whole)


# --------------------------------------------------------------------------- #
# round 5. Beside half a PEM block, the lines of a note are not the key's
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("text, kept, gone", [
    # words go only between two lines of the key, not before its first
    (f"{_B}\nNever\nshare\nq8Zk1yT2", ["Never\nshare\n"], ["q8Zk1yT2"]),
    (f"{_B}\nNever\nshare\n{_BODY}\nabcd\n{_BODY}\nrest.", ["Never\nshare\n", "rest."],
     [_BODY, "abcd"]),
    (f"q8Zk1yT2\nNever\nshare\n{_E}", ["\nNever\nshare\n"], ["q8Zk1yT2"]),
    # the one short last line of a key, which may read as a word, still goes
    (f"note\n{_BODY}\nBgkq\n{_E}\nafter", ["note\n", "\nafter"], [_BODY, "Bgkq", "PRIVATE KEY"]),
    # the lines of the key folded into one: a short piece next to the marker
    (f"hkiG9w0BAQEF {_BODY} {_BODY} q8Zk1yT2 {_E}", [], [_BODY, "q8Zk1yT2", "hkiG9w0BAQEF"]),
    (f"{_B} q8Zk1yT2 {_BODY} {_BODY}", [], [_BODY, "q8Zk1yT2"]),
])
def test_words_before_the_first_line_of_a_key_are_left(text, kept, gone):
    out = S.scrub(text)
    for part in kept:
        assert part in out, out
    for part in gone:
        assert part not in out, out
    assert "[private-key redacted]" in out
    assert S.scrub(out) == out, "not idempotent"


@pytest.mark.parametrize("text", [
    f"{_B}\nOnly COPY",
    f"{_B}\nOnly COPY\nthe file",
    f"Call MIKE ASAP\n{_E}",
    f"{_B}\nNever\nshare\nit",
    f"{_B}\nKeep your pwd=[secret redacted]",
    f"{_B}\nq8Zk1yT2 AQEF hkiG"[:len(_B) + 1] + "Keep your keys safe",
])
def test_lines_of_a_note_beside_a_pem_marker_are_left(text: str):
    assert S.scrub(text) == text


def test_a_marker_inside_what_was_cut_brings_nothing_back():
    text = f"{_B}\nProc-Type: {_B} q8Zk1yT2: note\nQUJD"
    out = S.scrub(text)
    assert out == "[private-key redacted]"
    assert S.scrub(out) == out


def test_scrub_twice_is_scrub_once_on_random_lines():
    import random
    rnd = random.Random(5)
    pieces = [_B, _E, "-----BEGIN RSA PRIVATE KEY-----", "\n", "\r\n", "\\n", " ", "\t", _BODY,
              "QUJD", "abcd", "hello", "Never deploy", "q8Zk1yT2", "+79161234567", "build_id9",
              "Proc-Type: 4,ENCRYPTED", "DEK-Info: AES-128-CBC,ABCD", "Authorization: ",
              "Bearer ", "Basic ", "token: ", "password: ", "pwd=", "admin:Pa55w0rd", "required",
              "Optional[str]", ".", ",", '"', "=", "\\", "Пароль: никогда", "Secret123", "**", "`",
              "(", ")", "[private-key redacted]", "[secret redacted]", "<private>", "</private>",
              "45bf766", "12345"]
    bad = []
    for _ in range(30_000):
        text = "".join(rnd.choice(pieces) for _ in range(rnd.randint(1, 14)))
        once = S.scrub(text)
        if S.scrub(once) != once:
            bad.append((text, once, S.scrub(once)))
    assert not bad, (len(bad), bad[:3])


# --------------------------------------------------------------------------- #
# round 6. The measure again, on the lines the standing checks did not have:
# the time on headers one inside another; a value with a note beside it is
# not a sentence; a rule inside markup is stored as written. What the checks
# allow is written here, not read from the code under test.
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("make", [
    lambda n: "Authorization:(" * (n // 15),
    lambda n: "(Authorization:" * (n // 15),
    lambda n: "authorization:" * (n // 14) + "token=",
    lambda n: "os.environ[authorization:" * (n // 25),
    lambda n: "Authorization:(" * (n // 16) + "required" + ")" * (n // 16),
    lambda n: "Authorization:required." * (n // 23),
    lambda n: "Authorization:${" * (n // 16),
    lambda n: ("Authorization:(" * 16 + " ") * (n // 241),
])
def test_scrub_time_is_linear_on_headers_one_inside_another(make):
    """`Authorization:(` 5000 times took 10 s and four times that for each
    doubling: a value that was kept was searched again from its start."""
    import time
    S.scrub(make(1000))

    def best(n: int) -> float:
        times = []
        for _ in range(3):
            t0 = time.perf_counter()
            S.scrub(make(n))
            times.append(time.perf_counter() - t0)
        return min(times)

    quarter, half = best(20_000), best(40_000)
    assert half < 0.5, f"{half:.2f}s"
    assert half < max(0.02, quarter * 3.2), (quarter, half)


@pytest.mark.parametrize("text, gone", [
    ("password: abcdef **x1**", "abcdef"),
    ("password: hunterhunter [prod]", "hunterhunter"),
    ("password: letmein `Zx9qLm2pRt7v`", "letmein"),
    ("password: letmein (x1)", "letmein"),
    ("password: huntersecret abc123def456", "huntersecret"),
    ("пароль: qwertyu Zx9!", "qwertyu"),
    ("password: abcdef** x1", "abcdef"),
    ("password: abcdef** more", "abcdef"),
    ("password: abcdef) more", "abcdef"),
])
def test_a_value_with_a_note_beside_it_is_not_a_sentence(text: str, gone: str):
    _cut(text, gone)


@pytest.mark.parametrize("text", [
    "**Пароль: никогда** — только файлом",
    "**password: always** from the vault",
    "- **Пароль: никогда.** Только файлом.",
    "_password: never_ in chat",
    "`password: always` from the vault",
    "«Пароль: никогда» — только файлом",
    "(password: always) from the vault",
    "**Пароль: никогда — только файлом**",
    "Пароль: никогда — только файлом",
    "Пароль: никогда, только файлом",
    "password: always from the vault",
    "password: correct horse battery staple",
    "password: never **in chat**",
])
def test_a_rule_about_the_password_is_stored_as_written_inside_markup(text: str):
    assert S.scrub(text) == text


import re as _re_t

# 0.13.0's own rule, written out: the check does not ask the code under test
# what 0.13.0 cut, nor what may be left
_ASSIGN_0_13 = _re_t.compile(
    r"""(?i)\b(password|passwd|pwd|secret|api[_\-]?key|token|access[_\-]?token)\b"""
    r"""(\s*[:=]\s*)(["']?)(?!\[[a-z\-]+ redacted\])([^\s"',;]{6,})(["']?)""")
_LETTERS = _re_t.compile(r"[^\W\d_]+")
_NAME_0_13 = _re_t.compile(r"(?i)(?:password|passwd|pwd|secret|api[_\-]?key|token|access[_\-]?token)[:=]")


def _allowed_to_stay(m, text: str) -> bool:
    """The owner's exceptions: a sentence after a bare colon — a word written
    as a word and after it one more word of letters; markup that closes after
    the first word opened before the name; a reference to where the secret is
    kept; the scheme's word, when a key after it is gone."""
    value = m[4]
    if value.lower() in ("bearer", "basic", "token"):
        return True
    if value.startswith(("${", "$(", "{{", "os.environ", "os.getenv", "process.env.", "!secret")):
        return True
    if value.startswith("$") and value[1:].replace("_", "").isalnum() and value[1:].isupper():
        return True
    if _NAME_0_13.fullmatch(value) and _re_t.match(r"""\s*["']?[^\s"',;]{6}""", text[m.end():]):
        return True             # a name with a value of its own after it
    if m[2].strip() != ":" or m[3] or m[5]:
        return False
    word = value.rstrip(".:!?…")
    close = word[len(word.rstrip("*`_~»)")):]
    word = word[:len(word) - len(close)].rstrip(".:!?…")
    opener = close[::-1].replace("»", "«").replace(")", "(")
    if close and not text[:m.start()].endswith(opener):
        return False
    if not (_LETTERS.fullmatch(word) and (word.islower() or word.istitle() or word.isupper())):
        return False
    rest = text[m.end():]
    if rest[:1] in (",", ";"):
        rest = rest[1:]
    if rest[:1] not in (" ", "\t"):
        return False
    rest = rest.lstrip(" \t")
    if rest[:1] in ("—", "–", "-") and rest[1:2] in (" ", "\t"):
        rest = rest[1:].lstrip(" \t")
    rest = rest.lstrip("(«*`_~")
    more = _LETTERS.match(rest)
    after = rest[more.end():more.end() + 1] if more else ""
    return more is not None and not (after.isalnum() or after == "_")


def _left_against_0_13(text: str) -> tuple[int, list[str]]:
    base, now = S._scrub_blocks_0_13(text), S.scrub(text)
    checked, left = 0, []
    for m in _ASSIGN_0_13.finditer(base):
        value = m[4]
        if "redacted]" in value or value.endswith("[secret"):
            continue
        checked += 1
        if value not in now or now.count(value) < text.count(value):
            continue
        if not _allowed_to_stay(m, base):
            left.append(value)
    return checked, left


@pytest.mark.parametrize("seed", [11, 12, 13])
def test_what_0_13_cut_is_cut_and_the_check_is_its_own(seed: int):
    checked, bad = 0, []
    for text in _random_assignments(seed, 20_000):
        count, left = _left_against_0_13(text)
        checked += count
        if left:
            bad.append((text, left))
    assert checked > 15_000, checked
    assert not bad, (len(bad), bad[:5])


_KEY = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7VJTUt9Us8cKj"


@pytest.mark.parametrize("text", [
    "secret: -----BEGIN RSA PRIVATE KEY-----\n" + _KEY + "\n" + _KEY,
    "token=-----BEGIN PRIVATE KEY-----\n" + _KEY,
    'secret: "-----BEGIN PRIVATE KEY-----\\n' + _KEY + "\\n" + _KEY,
    _KEY + "\n" + _KEY + "\nsecret=-----END PRIVATE KEY-----",
])
def test_a_key_after_a_name_goes_with_its_marker(text: str):
    out = S.scrub(text)
    assert _KEY not in out and _KEY[:24] not in out, out
    assert S.scrub(out) == out


def test_a_marker_after_a_name_with_no_key_is_cut_as_0_13_cut_it():
    assert "-----BEGIN" not in S.scrub("password: -----BEGIN and more")


@pytest.mark.parametrize("text, gone", [
    ("Authorization: Zm9vYmFyMTIz[note", "Zm9vYmFyMTIz"),
    ("Authorization: Zm9vYmFyMTIz[secret", "Zm9vYmFyMTIz"),
])
def test_a_value_that_is_cut_leaves_its_mark(text: str, gone: str):
    _cut(text, gone)


@pytest.mark.parametrize("text, gone", [
    ("password: token: abc123def456", "abc123def456"),
    ("password: token: hunter", "hunter"),
    ("token: Bearer password: abc123def456", "abc123def456"),
])
def test_a_name_after_a_name_is_a_name(text: str, gone: str):
    _cut(text, gone)


@pytest.mark.parametrize("text, gone", [
    ("TOKEN:hunter2--db_password: a.b.c.d", "hunter2"),
    ("pwd: qwertyuiopas-SECRET_KEY= x", "qwertyuiopas"),
    ("token=changeme__pwd= p4ss", "changeme"),
    ("password: secret: more", "secret:"),
    ("password: hunter: abc", "hunter"),
])
def test_a_value_glued_to_a_name_is_still_a_value(text: str, gone: str):
    assert gone not in S._scrub_0_13(text)
    _cut(text, gone)


@pytest.mark.parametrize("text", [
    "secret_key:=Zx9qLm2pRt7v", "$auth_token:=**a.b.c.d&", "Пароль:=hunter2hunter and",
    "'api_key' => 'Zx9qLm2pRt7v'", "password: Basic hellotoken: QUJDAuthorization: ",
    "password: hellotoken: QUJD1234", "token: token: token: token: \r\n",
    "%auth_token:=token a.b.c.d?@host", "DB_PASSWORD:=Token a.b.c.d$", "my_pwd:=Basic qwertyuiopas -H",
])
def test_scrub_twice_is_scrub_once_after_a_walrus_and_a_name(text: str):
    once = S.scrub(text)
    assert once != text and S.scrub(once) == once
    assert ":=" not in text or ":=" in once
