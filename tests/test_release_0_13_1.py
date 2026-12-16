"""0.13.1: a wider secret filter, the recap's child and its text, MCP hints."""
from __future__ import annotations

import re
import time
from datetime import datetime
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
# H2: personal data is not the filter's business (the filter that cut it was
# reverted: it cut the owner's own rules and took amounts for phones)
# --------------------------------------------------------------------------- #

def _luhn_digit(head: str) -> str:
    total = sum(n if i % 2 else (n * 2 - 9 if n > 4 else n * 2)
                for i, n in enumerate(int(c) for c in reversed(head)))
    return str(-total % 10)


_VISA = "411111111111111" + _luhn_digit("411111111111111")     # 4111 1111 1111 1111
_MIR = "220012345678901" + _luhn_digit("220012345678901")

# An address, a phone, a card, and what a working memory is full of.
PERSONAL_KEPT = [
    "письма слать с info@new-company.ru, копию на ivan.petrov@example.com",
    "write to ivan.petrov@example.com today, <a@b.io>",
    "call +7 (999) 123-45-67 after six, тел. +79991234567",
    "тел. 8 (999) 123-45-67, тел. 89991234567.",
    "tg +351 963 599 550, us +1-202-555-0143",
    f"карта {_VISA}, card {_VISA[:4]}-{_VISA[4:8]}-{_VISA[8:12]}-{_VISA[12:]}, мир {_MIR}",
    "tokens: 12345678",
    "ИНН 7707083893, ИНН 500100732259, КПП 770701001, БИК 044525225",
    "ОГРН 1027700132195, ОГРНИП 304500116000157",
    "р/с 40702810400000012345, к/с 30101810400000000225",
    "р/с 4070 2810 4000 0001 2345",
    "итого 2 876 тыс. руб., +4,8 млн, 1 234 567,89 руб., $1221.50, +2 876 000 руб.",
    "оборот 4 500 000 000 руб. и 12 000 000 000 токенов, +79 991 234 567 руб.",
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


@pytest.mark.parametrize("text", PERSONAL_KEPT)
def test_scrub_leaves_personal_data_and_numbers_alone(text: str):
    assert S.scrub(text) == text


def test_a_rule_with_an_address_and_a_phone_is_stored_as_written(home):
    conn = _conn(home)
    body = "Письма слать с info@new-company.ru; звонить +7 (999) 123-45-67; счёт на 89 991 234 567 руб."
    S.upsert(conn, S.MemoryItem(slug="mail-rule", kind="feedback", title="откуда слать", body=body))
    assert S.get(conn, "mail-rule").body == body
    assert "redacted]" not in S.scrub(body)


# --------------------------------------------------------------------------- #
# H6: the recap's text is filtered on its way to the model, to disk and back
# --------------------------------------------------------------------------- #

import json                                              # noqa: E402
import os                                                # noqa: E402
import sys                                               # noqa: E402
from types import SimpleNamespace                        # noqa: E402

from click.testing import CliRunner                      # noqa: E402

from skillmem import hooks as H                          # noqa: E402
from skillmem.cli import main as cli_main                # noqa: E402

SID = "abcd1234-ffff-0000-1111-222233334444"
SECRETS = ["AKIAIOSFODNN7EXAMPLE", _GH, "sk-" + "abcdefghij0123456789ABCD",
           "hunter2hunter", "p4ssw0rdp4ss"]
LEAK = (f"aws {SECRETS[0]} github {SECRETS[1]} key {SECRETS[2]} "
        f"DB_PASSWORD={SECRETS[3]} postgres://app:{SECRETS[4]}@db/x")


@pytest.fixture
def recap_env(home: Path, monkeypatch, tmp_path: Path) -> dict:
    monkeypatch.setenv("SKILLMEM_HOOK_LOG", str(tmp_path / "hooks.log"))
    monkeypatch.setenv("SKILLMEM_DB", str(home / "memory.db"))
    monkeypatch.delenv("SKILLMEM_NO_RECAP", raising=False)
    monkeypatch.delenv(H.RECAP_CHILD_ENV, raising=False)
    _conn(home).close()
    proj = tmp_path / "projects" / "-Users-someone"
    proj.mkdir(parents=True)
    transcript = proj / "sess.jsonl"
    transcript.write_text("\n".join(
        json.dumps({"type": "user", "message": {"content": [
            {"type": "text", "text": f"turn {i}: we deploy with {LEAK}"}]}})
        for i in range(25)) + "\n", encoding="utf-8")
    return {"session_id": SID, "transcript_path": str(transcript),
            "db": home / "memory.db", "log": tmp_path / "hooks.log", "memory": proj / "memory"}


def _hook(env: dict, name: str, **more) -> str:
    payload = {"session_id": env["session_id"], "transcript_path": env["transcript_path"], **more}
    result = CliRunner().invoke(cli_main, ["--db", str(env["db"]), "hook", name],
                                input=json.dumps(payload), catch_exceptions=False)
    assert result.exit_code == 0, result.output
    return result.output


def _events(env: dict) -> list[dict]:
    log = env["log"]
    return [json.loads(l) for l in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


def _fake_model(monkeypatch, answer: str) -> list[dict]:
    calls: list[dict] = []
    monkeypatch.setattr(H.shutil, "which", lambda *_: "/fake/claude")

    def run(argv, **kw):
        calls.append({"argv": list(argv), **kw})
        return SimpleNamespace(stdout=answer.encode("utf-8"), returncode=0, stderr=b"")

    monkeypatch.setattr(H, "_run_child", run)
    return calls


def test_a_secret_in_the_transcript_reaches_no_model_no_note_and_no_next_session(
        recap_env, monkeypatch):
    # a model that repeats what it was shown, and what it was not
    calls = _fake_model(monkeypatch, "## DONE\nDeployed. " + LEAK + "\n" + "x" * 120)
    _hook(recap_env, "session-recap", hook_event_name="Stop")
    assert len(calls) == 1, _events(recap_env)
    sent = calls[0]["input"].decode("utf-8")
    assert "we deploy with" in sent
    notes = list(recap_env["memory"].glob("session-*.md"))
    assert len(notes) == 1, _events(recap_env)
    note = notes[0].read_text(encoding="utf-8")
    shown = _hook(recap_env, "session-history")
    assert "Deployed." in note and "Deployed." in shown
    for secret in SECRETS:
        assert secret not in sent, "sent to the model"
        assert secret not in note, "written to the note"
        assert secret not in shown, "shown to the next session"
    conn = S.connect(recap_env["db"])
    stored = S.get(conn, notes[0].stem)
    assert stored is not None and not any(s in S.load_body(stored) for s in SECRETS)
    # the note's own lines are not what the filter is for
    assert f"source_session: {SID}" in note and "transcript_bytes: " in note


def test_session_history_filters_a_note_written_before_and_leaves_the_file(recap_env):
    recap_env["memory"].mkdir()
    old = recap_env["memory"] / "session-2026-11-01-abcd1234ffff.md"
    raw = f"---\nname: {old.stem}\n---\n\n## DONE\nold recap, {LEAK}\n"
    old.write_text(raw, encoding="utf-8")
    shown = _hook(recap_env, "session-history")
    assert "old recap" in shown
    assert not any(secret in shown for secret in SECRETS)
    assert old.read_text(encoding="utf-8") == raw


def test_a_secret_across_the_edge_of_the_window_leaves_no_tail(recap_env, monkeypatch):
    """The window is the transcript's last bytes: its first byte can fall
    inside a secret, whose name is then outside and whose value is inside."""
    calls = _fake_model(monkeypatch, "## DONE\n" + "x" * 150)
    secret = "Zq9" * 20                               # 60 characters, no spaces
    tail = "user: " + "и так далее " * 40
    for cut in (5, 30, 55):                           # the edge at three places in the value
        text = "x" * 9000 + " DB_PASSWORD=" + secret + " " + tail
        monkeypatch.setattr(H, "_filter_transcript", lambda _p, text=text: text)
        monkeypatch.setattr(H, "RECAP_MAX_TRANSCRIPT",
                            len((secret[cut:] + " " + tail).encode("utf-8")))
        monkeypatch.setattr(H, "RECAP_MIN_INTERVAL", 0)
        _hook(recap_env, "session-recap", hook_event_name="Stop")
        sent = calls[-1]["input"].decode("utf-8")
        assert "и так далее" in sent
        assert secret[-20:] not in sent, f"the tail of the value was sent (cut at {cut})"
    assert len(calls) == 3, _events(recap_env)


# --------------------------------------------------------------------------- #
# H3: the recap's child dies with its timeout, the watchdog and the hook
# --------------------------------------------------------------------------- #

import signal                                            # noqa: E402
import subprocess                                        # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
posix = pytest.mark.skipif(os.name == "nt", reason="process groups; a shell script for claude")

# a `claude` that never answers and has a child of its own
SLOW_CLAUDE = '#!/bin/sh\nsleep 60 &\necho "$$ $!" > "$PIDFILE"\nsleep 60\n'


def _alive(pid: int) -> bool:
    out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)],
                         capture_output=True, text=True).stdout.strip()
    return bool(out) and not out.startswith("Z")


def _pids(pidfile: Path, wait: float = 10) -> list[int]:
    until = time.monotonic() + wait
    while time.monotonic() < until:
        if pidfile.exists() and len(pidfile.read_text().split()) == 2:
            return [int(p) for p in pidfile.read_text().split()]
        time.sleep(0.05)
    raise AssertionError("the stand-in claude did not start")


def _all_dead(pids: list[int], wait: float = 5) -> bool:
    until = time.monotonic() + wait
    while time.monotonic() < until:
        if not any(_alive(p) for p in pids):
            return True
        time.sleep(0.1)
    return False


def _reap(pids: list[int]) -> None:
    for pid in pids:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


@pytest.fixture
def slow_claude(tmp_path: Path) -> dict:
    home = tmp_path / "home"
    (home / "bin").mkdir(parents=True)
    claude = home / "bin" / "claude"
    claude.write_text(SLOW_CLAUDE, encoding="utf-8")
    claude.chmod(0o755)
    transcript = home / "sess.jsonl"
    transcript.write_text("\n".join(
        json.dumps({"type": "user", "message": {"content": f"question {i} about the deploy"}})
        for i in range(25)) + "\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("SKILLMEM_", "MEM_", "XDG_"))}
    env.update(HOME=str(home), SKILLMEM_HOME=str(home / "store"),
               SKILLMEM_STATE_DIR=str(home / "state"), PYTHONPATH=str(ROOT),
               SKILLMEM_RECAP_STOP_MODEL="1",   # Stop calls the model here
               PIDFILE=str(home / "pids"),
               PATH=f"{home / 'bin'}{os.pathsep}{env.get('PATH', '')}")
    return {"claude": claude, "env": env, "pidfile": home / "pids",
            "log": home / "state" / "hooks.log",
            "stdin": json.dumps({"session_id": SID, "transcript_path": str(transcript),
                                 "hook_event_name": "Stop"}).encode()}


@posix
def test_the_timeout_kills_the_child_and_what_it_started(slow_claude):
    started = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        H._run_child([str(slow_claude["claude"])], input=b"", timeout=1.0,
                     env=slow_claude["env"])
    pids = _pids(slow_claude["pidfile"])
    try:
        assert time.monotonic() - started < 8
        assert _all_dead(pids), "a process of the child's group outlived the timeout"
        assert not H._children
    finally:
        _reap(pids)


@posix
def test_the_child_runs_in_its_own_process_group(slow_claude):
    slow_claude["claude"].write_text('#!/bin/sh\nps -o pgid= -p $$\n', encoding="utf-8")
    done = H._run_child([str(slow_claude["claude"])], input=b"", timeout=10,
                        env=slow_claude["env"])
    assert done.returncode == 0
    assert int(done.stdout.split()[0]) != os.getpgrp()


@posix
def test_the_watchdog_takes_the_child_down_with_the_hook(slow_claude):
    # the limits scaled down, the reserve off: the watchdog comes first
    driver = ("import sys, skillmem.hooks as H; "
              "H.RECAP_HOOK_LIMIT.update(Stop=7, SessionEnd=7); H.RECAP_RESERVE = -100; "
              "from skillmem.cli import main; main(['hook', 'session-recap'])")
    result = subprocess.run([sys.executable, "-P", "-c", driver], input=slow_claude["stdin"],
                            capture_output=True, env=slow_claude["env"], cwd=ROOT, timeout=30)
    pids = _pids(slow_claude["pidfile"])
    try:
        assert result.returncode == 0, result.stderr
        (ev,) = [json.loads(l) for l in slow_claude["log"].read_text().splitlines()]
        assert ev["reason"] == "watchdog after 2s" and ev["ms"] >= 1900
        assert _all_dead(pids), "the child outlived the hook the watchdog ended"
    finally:
        _reap(pids)


@posix
def test_sigterm_to_the_hook_takes_the_child_down_and_is_logged(slow_claude):
    """Claude Code ends a hook that ran out of its time; so can anyone."""
    hook = subprocess.Popen(
        [sys.executable, "-P", "-c", "from skillmem.cli import main; main(['hook', 'session-recap'])"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=slow_claude["env"], cwd=ROOT)
    hook.stdin.write(slow_claude["stdin"])
    hook.stdin.close()
    pids = _pids(slow_claude["pidfile"])
    try:
        hook.send_signal(signal.SIGTERM)
        hook.wait(timeout=15)
        assert _all_dead(pids), "the child outlived a hook that was told to stop"
        (ev,) = [json.loads(l) for l in slow_claude["log"].read_text().splitlines()]
        assert (ev["status"], ev["reason"]) == ("failed", "terminated (SIGTERM)")
        assert isinstance(ev["ms"], int)
    finally:
        hook.kill()
        _reap(pids)


def test_every_recap_writes_how_long_it_took(recap_env, monkeypatch):
    """`ms` on the hook log line: for a recap that wrote its note and for one
    whose model ran out of time."""
    _fake_model(monkeypatch, "## DONE\n" + "x" * 150)
    _hook(recap_env, "session-recap", hook_event_name="Stop")

    def late(argv, **kw):
        raise subprocess.TimeoutExpired(argv, kw["timeout"])

    monkeypatch.setattr(H, "_run_child", late)
    _hook(recap_env, "session-recap", hook_event_name="SessionEnd")
    done, cut = _events(recap_env)
    assert done["status"] == "ok" and isinstance(done["ms"], int) and done["ms"] >= 0
    assert cut["status"] == "failed" and cut["reason"].startswith("timeout after")
    assert isinstance(cut["ms"], int)


def test_the_models_time_is_counted_from_the_hooks_limit_not_35_seconds(recap_env, monkeypatch):
    calls = _fake_model(monkeypatch, "## DONE\n" + "x" * 150)
    _hook(recap_env, "session-recap", hook_event_name="Stop")
    stop = H.RECAP_HOOK_LIMIT["Stop"] - H.RECAP_WATCHDOG_MARGIN - H.RECAP_RESERVE
    near = stop + 1e-6          # Windows: a clock that had not moved gave 75.00000000000023
    assert stop == 75 and min(H.RECAP_TIMEOUT, stop) - 2 <= calls[0]["timeout"] <= near
    assert calls[0]["timeout"] > 35
    monkeypatch.setattr(H, "RECAP_TIMEOUT", 600)        # the hook's limit holds it, nothing else
    recap_env["session_id"] = "eeee5555-ffff-0000-1111-222233334444"
    _hook(recap_env, "session-recap", hook_event_name="Stop")
    assert stop - 2 <= calls[1]["timeout"] <= near


# --------------------------------------------------------------------------- #
# H7: mem_learn's defaults and what it says about a duplicate
# --------------------------------------------------------------------------- #

@pytest.fixture
def mcp(home):
    from skillmem import mcp_server as m
    m._CONN = None
    yield m
    if m._CONN is not None:
        m._CONN.close()
        m._CONN = None


def _answer(result) -> dict:
    return json.loads(result[0].text)


def _learn(mcp, slug: str, **more) -> dict:
    return _answer(mcp._tool_learn({
        "slug": slug, "title": "Deploy the nginx config with a reload",
        "trigger": "the nginx config changed and has to go live",
        "steps": "nginx -t, then systemctl reload nginx, then curl the health page",
        "outcome": "success", **more}))


def test_a_learned_skill_is_private_unless_the_caller_says_otherwise(mcp):
    assert _learn(mcp, "skill-nginx-reload")["ok"]
    conn = mcp._shared_conn()
    assert S.get(conn, "skill-nginx-reload").visibility == "private"
    assert S.MemoryItem(slug="x", kind="skill", title="t", body="b").visibility == "private"
    assert _learn(mcp, "skill-nginx-public", visibility="public", check_conflicts=False)["ok"]
    assert S.get(conn, "skill-nginx-public").visibility == "public"
    (tool,) = [t for t in mcp.TOOLS if t.name == "mem_learn"]
    assert tool.inputSchema["properties"]["visibility"]["default"] == "private"


def test_a_duplicate_is_answered_with_update_first(mcp):
    assert _learn(mcp, "skill-nginx-reload")["ok"]
    refused = _learn(mcp, "skill-nginx-reload-again")
    assert refused["error"].startswith("duplicate-candidates:")
    assert "skill-nginx-reload" in refused["error"]
    hint = refused["hint"]
    assert "mem_update" in hint and "check_conflicts=false" in hint
    assert hint.index("mem_update") < hint.index("check_conflicts=false")
    assert S.get(mcp._shared_conn(), "skill-nginx-reload-again") is None


def test_a_skipped_duplicate_check_is_said_in_the_answer(mcp):
    assert "conflict_check" not in _learn(mcp, "skill-nginx-reload")
    forced = _learn(mcp, "skill-nginx-reload-again", check_conflicts=False)
    assert forced["ok"] and "skipped" in forced["conflict_check"]


def test_the_pending_file_is_replaced_not_rewritten(home, monkeypatch):
    """A reader between the truncation and the write saw an empty file."""
    H._write_pending("sess-1", {"pending": [["a", "h"]], "offered": ["a"]})
    path = H._pending_file("sess-1")
    before = path.stat().st_ino
    monkeypatch.setattr(Path, "write_text", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("written in place")))
    H._write_pending("sess-1", {"pending": [], "offered": ["a", "b"]})
    assert H._read_pending("sess-1") == {"pending": [], "offered": ["a", "b"]}
    assert path.stat().st_ino != before
    assert [p.name for p in path.parent.iterdir()] == [path.name]


# --------------------------------------------------------------------------- #
# H5: was the semantic layer there; what a new record may be called
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("on", [True, False])
def test_search_and_recall_say_whether_the_semantic_layer_took_part(mcp, monkeypatch, on):
    from skillmem import embed
    monkeypatch.setattr(embed, "available", lambda: on)
    if not on:
        monkeypatch.setenv("MEM_SEMANTIC", "0")
    assert _learn(mcp, "skill-nginx-reload")["ok"]
    for tool, query in ((mcp._tool_search, "nginx"), (mcp._tool_recall, "reload nginx config")):
        found = _answer(tool({"query": query}))
        assert found["count"] >= 1 and found["semantic"] is on
        assert "semantic layer is off" not in found.get("warning", "")
        nothing = _answer(tool({"query": "zzzqqq-nothing-like-this"}))
        assert nothing["count"] == 0 and nothing["semantic"] is on
        assert ("semantic layer is off" in nothing.get("warning", "")) is (not on)


BAD_SLUGS = ["../etc/passwd", "a/b", "a..b", "with space", "Skill-Deploy", "скилл-деплой",
             "skill\nnewline", ".hidden", "-lead", "trail-", "a\\b", "x" * 121, "tab\tslug"]
GOOD_SLUGS = ["skill-deploy-nginx", "skill_deploy.v2", "a", "2026-12-10-note", "a--b", "x" * 120]


@pytest.mark.parametrize("slug", BAD_SLUGS)
def test_a_new_record_with_a_bad_slug_is_refused_and_told_why(mcp, slug):
    for refused in (_learn(mcp, slug, check_conflicts=False),
                    _answer(mcp._tool_write({"slug": slug, "title": "t",
                                             "body": "some body text", "check_conflicts": False}))):
        assert "invalid slug" in refused.get("error", ""), refused
        assert "lowercase" in refused["error"] and "skill-deploy-nginx" in refused["error"]
    assert S.get(mcp._shared_conn(), slug) is None


@pytest.mark.parametrize("slug", GOOD_SLUGS)
def test_a_new_record_with_a_plain_slug_is_written(mcp, slug):
    assert _answer(mcp._tool_write({"slug": slug, "title": "t", "body": "some body text",
                                    "check_conflicts": False})).get("ok")


@pytest.mark.parametrize("slug", ["Skill-Deploy", "скилл-деплой", "with space", "a..b"])
def test_records_with_old_slugs_are_read_and_updated_as_before(mcp, slug):
    conn = mcp._shared_conn()
    S.upsert(conn, S.MemoryItem(slug=slug, kind="skill", title="old one",
                                body=S.skill_body("old trigger", "old steps", "success", None)))
    assert _answer(mcp._tool_get({"slug": slug}))["slug"] == slug
    assert _answer(mcp._tool_update({"slug": slug, "body": "new words here", "reason": "fix"})).get("ok")
    assert S.get(conn, slug).body == "new words here"
    assert "error" not in _answer(mcp._tool_reinforce({"slug": slug}))


def test_files_and_the_owner_at_a_terminal_name_records_as_before(home):
    """The rule is for what an agent names. A memory file's name is not the
    agent's to pick (and is Cyrillic often enough), nor is the owner's own."""
    conn = _conn(home)
    S.upsert(conn, S.MemoryItem(slug="Заметка владельца", kind="note", title="t", body="b"))
    S.upsert(conn, S.MemoryItem(slug="правило-из-файла", kind="note", title="t", body="b"),
             surface="migrate")
    assert S.get(conn, "Заметка владельца") and S.get(conn, "правило-из-файла")
    S.upsert(conn, S.MemoryItem(slug="team/rule", kind="note", title="t", body="b"),
             surface="http", check_conflicts=False)       # addressable there since 0.11.3
    with pytest.raises(ValueError, match="invalid slug"):
        S.upsert(conn, S.MemoryItem(slug="Плохой", kind="note", title="t", body="b"),
                 surface="mcp", check_conflicts=False)


# --------------------------------------------------------------------------- #
# step 6: an import beside a recap (`index-failed OperationalError`)
# --------------------------------------------------------------------------- #

from skillmem import migrate as MG                       # noqa: E402


def _memory_dir(path: Path, count: int) -> Path:
    path.mkdir(parents=True)
    for i in range(count):
        (path / f"rule-{i:05d}.md").write_text(
            f"---\nname: rule-{i:05d}\nmetadata:\n  type: feedback\n---\n\n"
            f"Rule number {i}: deploy only through the gate, never by hand.\n", encoding="utf-8")
    return path


def test_importing_a_directory_again_writes_nothing(home, tmp_path):
    conn = _conn(home)
    source = _memory_dir(tmp_path / "memory", 40)
    first = MG.import_dir(conn, source)
    assert (first.inserted, first.updated, first.failed) == (40, 0, [])
    stamp = S.get(conn, "rule-00007").updated_at
    conn.execute("UPDATE memory_items SET updated_at = 5 WHERE slug = 'rule-00007'")
    written = conn.total_changes
    statements: list[str] = []
    conn.set_trace_callback(statements.append)
    again = MG.import_dir(conn, source)
    conn.set_trace_callback(None)
    assert (again.inserted, again.updated, again.failed) == (0, 40, [])
    assert conn.total_changes == written, "an unchanged file was written"
    assert not [s for s in statements if s.lstrip().upper().startswith(
        ("BEGIN", "INSERT", "UPDATE", "DELETE", "SAVEPOINT"))], "a write lock was asked for"
    assert S.get(conn, "rule-00007").updated_at == 5 and stamp != 5

    # an edited file, a new one and a removed row are still seen
    (source / "rule-00003.md").write_text(
        "---\nname: rule-00003\nmetadata:\n  type: feedback\n---\n\nRewritten.\n", encoding="utf-8")
    (source / "rule-new.md").write_text("A new rule, with no frontmatter.\n", encoding="utf-8")
    third = MG.import_dir(conn, source)
    assert (third.inserted, third.updated, third.failed) == (1, 40, [])
    assert S.get(conn, "rule-00003").body.strip() == "Rewritten."
    assert conn.total_changes > written


@pytest.mark.skipif(MG._one_transaction(), reason="macOS with an SQLite that has the "
                    "WAL-reset bug: the import holds the lock there, see migrate._one_transaction")
def test_an_import_does_not_hold_the_write_lock_for_the_whole_directory(home, tmp_path):
    """Two processes on one database: a directory being imported, and a
    recap's note being indexed with little patience. Before, the import was
    one transaction and the note waited it out (`index-failed
    OperationalError`, the note on disk and not in the database)."""
    db = home / "memory.db"
    _conn(home).close()
    source = _memory_dir(tmp_path / "memory", 3000)
    notes = tmp_path / "notes"
    notes.mkdir()
    env = {**os.environ, "PYTHONPATH": str(ROOT), "SKILLMEM_DB": str(db)}
    driver = ("import sys; from pathlib import Path; "
              "from skillmem import storage as S, migrate as M; "
              "c = S.connect(S.default_db_path()); S.init_schema(c); "
              "print('go', flush=True); "
              "r = M.import_dir(c, Path(sys.argv[1])); "
              "print(r.inserted, r.updated, len(r.failed))")
    importer = subprocess.Popen([sys.executable, "-P", "-c", driver, str(source)],
                                env=env, cwd=ROOT, stdout=subprocess.PIPE, text=True)
    try:
        assert importer.stdout.readline().strip() == "go"
        time.sleep(0.05)                                # inside its first files
        indexed, during = [], 0
        while importer.poll() is None or not indexed:
            note = notes / f"session-2026-12-10-{len(indexed):012x}.md"
            note.write_text(f"---\nname: {note.stem}\nmetadata:\n  type: note\n---\n\n"
                            f"## DONE\nrecap number {len(indexed)}\n", encoding="utf-8")
            running = importer.poll() is None
            H._index_note(note, patience_ms=400)        # raises what the log called index-failed
            during += running and importer.poll() is None
            indexed.append(note.stem)
            time.sleep(0.02)
        out, _ = importer.communicate(timeout=60)
    finally:
        importer.kill()
    assert out.split() == ["3000", "0", "0"], out
    assert during >= 3, f"only {during} notes were indexed while the import ran"
    have = {r[0] for r in S.connect(db).execute("SELECT slug FROM memory_items")}
    assert len(have) == 3000 + len(indexed) and set(indexed) <= have


# --------------------------------------------------------------------------- #
# step 6a: the final recap keeps to the limit on parallel model calls
# --------------------------------------------------------------------------- #

import threading                                         # noqa: E402


def _take_every_slot() -> list:
    d = H._state_dir() / "recap-slots"
    d.mkdir(parents=True, exist_ok=True)
    held = [H._try_lock(d / f"slot{i}.lock") for i in range(H.RECAP_MAX_PARALLEL)]
    assert all(held)
    return held


def test_the_final_recap_calls_no_model_when_every_slot_is_busy(recap_env, monkeypatch):
    calls = _fake_model(monkeypatch, "## DONE\n" + "x" * 150)
    monkeypatch.setattr(H, "RECAP_FINAL_MIN_CALL", 10_000)      # no time to wait in
    held = _take_every_slot()
    try:
        _hook(recap_env, "session-recap", hook_event_name="SessionEnd")
    finally:
        for lock in held:
            H._release(lock)
    assert calls == [], "a model call beyond the limit"
    (ev,) = _events(recap_env)
    assert (ev["status"], ev["reason"]) == ("skip", "skip:busy")
    assert "final-runs-without-slot" not in ev.get("notes", [])
    _hook(recap_env, "session-recap", hook_event_name="SessionEnd")     # a slot is free now
    assert len(calls) == 1 and _events(recap_env)[-1]["status"] == "ok"


def test_the_final_recap_waits_for_a_slot_while_there_is_time(recap_env, monkeypatch):
    calls = _fake_model(monkeypatch, "## DONE\n" + "x" * 150)
    held = _take_every_slot()
    timer = threading.Timer(0.7, lambda: H._release(held[0]))
    timer.start()
    try:
        _hook(recap_env, "session-recap", hook_event_name="SessionEnd")
    finally:
        timer.cancel()
        for lock in held:
            H._release(lock)
    assert len(calls) == 1
    (ev,) = _events(recap_env)
    assert ev["status"] == "ok" and ev["ms"] >= 600
    # the wait came out of the model's time
    assert calls[0]["timeout"] <= H.RECAP_HOOK_LIMIT["SessionEnd"] - H.RECAP_WATCHDOG_MARGIN \
        - H.RECAP_RESERVE


def test_a_recap_asked_for_by_hand_is_not_dropped_for_a_busy_slot(recap_env, monkeypatch):
    calls = _fake_model(monkeypatch, "## DONE\n" + "x" * 150)
    held = _take_every_slot()
    try:
        problem = H.run_recap({"session_id": recap_env["session_id"],
                               "transcript_path": recap_env["transcript_path"],
                               "hook_event_name": "Manual", "force": True})
    finally:
        for lock in held:
            H._release(lock)
    assert problem == "" and len(calls) == 1


# --------------------------------------------------------------------------- #
# step 11: Stop writes a mechanical note; the model is called when the session ends
# --------------------------------------------------------------------------- #

def _turns(extra_user: str | None = None) -> list[dict]:
    """A transcript in Claude Code's shape: requests, tool calls, their
    results, answers, and the plumbing in between."""
    def user(text): return {"type": "user", "message": {"role": "user", "content": text}}
    def result(tool_id): return {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": tool_id, "content": "ok, 3 passed"}]}}
    def assistant(*blocks): return {"type": "assistant", "message": {
        "role": "assistant", "content": list(blocks)}}
    def text(t): return {"type": "text", "text": t}
    def tool(name, tool_id, **given): return {"type": "tool_use", "id": tool_id, "name": name,
                                              "input": given}
    turns = [
        {"type": "summary", "summary": "nginx work"},
        user("<system-reminder>hook output</system-reminder>"),
        user(f"Почини перезагрузку nginx после деплоя. Ключ, если надо: {LEAK}"),
        assistant({"type": "thinking", "thinking": "look at the unit first"},
                  text("Смотрю конфиг и скрипт деплоя."),
                  tool("Read", "t1", file_path="/srv/app/deploy.sh")),
        result("t1"),
        assistant(tool("Edit", "t2", file_path="/srv/app/deploy.sh",
                       old_string="restart", new_string="reload")),
        result("t2"),
        assistant(tool("Bash", "t3", command="nginx -t && systemctl reload nginx")),
        result("t3"),
        assistant(tool("Write", "t4", file_path="/srv/app/docs/DEPLOY.md", content="reload")),
        result("t4"),
        assistant(text("Готово: deploy.sh теперь делает reload вместо restart, "
                       "проверка nginx -t перед ним. Описал в docs/DEPLOY.md.")),
        user("Теперь добавь проверку health-страницы после reload"),
        assistant(tool("Edit", "t5", file_path="/srv/app/deploy.sh",
                       old_string="reload", new_string="reload && curl -f localhost/health")),
        result("t5"),
        assistant(tool("Bash", "t6", command="bash deploy.sh --dry-run")),
        result("t6"),
        assistant(text("Добавил curl -f localhost/health после reload; сухой прогон прошёл.")),
    ]
    if extra_user:
        turns.append(user(extra_user))
    return turns + [{"type": "system", "content": "padding"}] * 10


@pytest.fixture
def worked(recap_env, monkeypatch) -> dict:
    """The default: SKILLMEM_RECAP_STOP_MODEL is not set."""
    monkeypatch.delenv("SKILLMEM_RECAP_STOP_MODEL", raising=False)
    monkeypatch.setattr(H, "RECAP_MIN_INTERVAL", 0)
    Path(recap_env["transcript_path"]).write_text(
        "\n".join(json.dumps(t, ensure_ascii=False) for t in _turns()) + "\n", encoding="utf-8")
    return recap_env


def _note_text(env: dict) -> str:
    (note,) = env["memory"].glob("session-*.md")
    return note.read_text(encoding="utf-8")


def test_stop_writes_a_note_with_no_claude_on_the_machine(worked, monkeypatch):
    monkeypatch.setattr(H.shutil, "which", lambda *_: None)
    monkeypatch.setattr(H, "_run_child", lambda *a, **k: pytest.fail("a model was called"))
    _hook(worked, "session-recap", hook_event_name="Stop")
    (ev,) = _events(worked)
    assert ev["status"] == "ok", ev
    note = _note_text(worked)
    assert "\n  recap: mechanical\n" in note and f"source_session: {SID}" in note
    assert "## DONE" in note and "## REQUESTS" in note
    assert "/srv/app/deploy.sh" in note and "/srv/app/docs/DEPLOY.md" in note
    assert "Edit ×2" in note and "Bash ×2" in note and "Read ×1" in note
    assert "Теперь добавь проверку health-страницы" in note
    assert "Добавил curl -f localhost/health" in note            # how it ended
    # nothing a model would have to decide, and no plumbing
    assert "## DECISIONS" not in note and "## UNFINISHED" not in note
    assert "system-reminder" not in note and "3 passed" not in note and "thinking" not in note
    for secret in SECRETS:
        assert secret not in note
    stored = S.get(S.connect(worked["db"]), next(worked["memory"].glob("session-*.md")).stem)
    assert stored is not None and stored.origin == "derived"
    shown = _hook(worked, "session-history")
    assert "Теперь добавь проверку health-страницы" in shown or "Files changed" in shown
    assert not any(secret in shown for secret in SECRETS)


def test_stop_does_not_call_the_model_and_session_end_calls_it_once(worked, monkeypatch):
    calls = _fake_model(monkeypatch, "## DECISIONS\nreload, not restart.\n" + "x" * 120)
    _hook(worked, "session-recap", hook_event_name="Stop")
    _hook(worked, "session-recap", hook_event_name="Stop")
    assert calls == []
    assert [e["reason"] for e in _events(worked)] == ["", "skip:unchanged"]
    assert "recap: mechanical" in _note_text(worked)
    _hook(worked, "session-recap", hook_event_name="SessionEnd")
    assert len(calls) == 1
    note = _note_text(worked)
    assert "## DECISIONS" in note and "recap: mechanical" not in note


def test_the_mechanical_note_stays_when_the_final_recap_gets_no_model(worked, monkeypatch):
    calls = _fake_model(monkeypatch, "## DONE\n" + "x" * 150)
    monkeypatch.setattr(H, "RECAP_FINAL_MIN_CALL", 10_000)
    held = _take_every_slot()
    try:                                        # no Stop before it: the session was short
        _hook(worked, "session-recap", hook_event_name="SessionEnd")
    finally:
        for lock in held:
            H._release(lock)
    assert calls == [] and _events(worked)[-1]["reason"] == "skip:busy"
    assert "recap: mechanical" in _note_text(worked) and "## REQUESTS" in _note_text(worked)

    def late(argv, **kw):
        raise subprocess.TimeoutExpired(argv, kw["timeout"])

    monkeypatch.setattr(H, "_run_child", late)
    _hook(worked, "session-recap", hook_event_name="SessionEnd")
    assert _events(worked)[-1]["reason"].startswith("timeout after")
    assert "recap: mechanical" in _note_text(worked)


def test_a_request_left_without_an_answer_is_the_unfinished_one(worked, monkeypatch):
    Path(worked["transcript_path"]).write_text("\n".join(
        json.dumps(t, ensure_ascii=False)
        for t in _turns("А ещё откати вчерашний релиз")) + "\n", encoding="utf-8")
    _hook(worked, "session-recap", hook_event_name="Stop")
    note = _note_text(worked)
    assert "## UNFINISHED" in note
    assert "The last request got no answer: А ещё откати вчерашний релиз" in note
    assert note.index("## UNFINISHED") < note.index("## DONE")


def test_a_note_the_model_wrote_is_not_replaced_by_a_mechanical_one(worked, monkeypatch):
    calls = _fake_model(monkeypatch, "## DECISIONS\nreload, not restart.\n" + "x" * 120)
    _hook(worked, "session-recap", hook_event_name="SessionEnd")
    models = _note_text(worked)
    assert "## DECISIONS" in models
    with Path(worked["transcript_path"]).open("a", encoding="utf-8") as fh:    # resumed
        fh.write(json.dumps({"type": "user", "message": {"content": "ещё вопрос после паузы"}}) + "\n")
    _hook(worked, "session-recap", hook_event_name="Stop")
    note = _note_text(worked)
    assert "recap: mechanical" not in note and len(calls) == 1
    assert "## DECISIONS\nreload, not restart.\n" + "x" * 120 in note      # whole


def _resumed(env: dict, monkeypatch, request: str) -> tuple[list[dict], str]:
    """The session ended, a model wrote its note, and the session went on."""
    calls = _fake_model(monkeypatch, "## DECISIONS\nreload, not restart.\n" + "x" * 120)
    _hook(env, "session-recap", hook_event_name="SessionEnd")
    models = _note_text(env)
    assert "## DECISIONS" in models and len(calls) == 1
    _more(env, request)
    return calls, models


def _more(env: dict, request: str) -> None:
    with Path(env["transcript_path"]).open("a", encoding="utf-8") as fh:
        for rec in ({"type": "user", "message": {"content": request}},
                    {"type": "assistant", "message": {"content": [
                        {"type": "tool_use", "id": "t9", "name": "Write",
                         "input": {"file_path": "/srv/app/ROLLBACK.md"}}]}}):
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def test_work_after_the_models_note_is_added_below_it(worked, monkeypatch):
    """Review, round 3: with a model's note on disk Stop wrote nothing, and a
    final recap that got no slot wrote nothing either: what the session did
    after the note was in no note at all."""
    calls, models = _resumed(worked, monkeypatch, f"откати вчерашний релиз, ключ {LEAK}")
    read = re.search(r"transcript_bytes: (\d+)", models)[1]
    _hook(worked, "session-recap", hook_event_name="Stop")
    assert _events(worked)[-1]["status"] == "ok" and len(calls) == 1
    note = _note_text(worked)
    body, after = note.split(H._AFTER_RECAP)
    assert "## DECISIONS\nreload, not restart.\n" + "x" * 120 in body
    assert "recap: mechanical" not in body
    assert "откати вчерашний релиз" in after and "/srv/app/ROLLBACK.md" in after
    assert "Почини перезагрузку nginx" not in after       # what the model had read
    assert not any(secret in note for secret in SECRETS)
    stored = S.get(S.connect(worked["db"]), next(worked["memory"].glob("session-*.md")).stem)
    assert stored is not None and "откати вчерашний релиз" in stored.body
    # nothing new: the note stands, and the transcript is not read again at once
    monkeypatch.setattr(H, "RECAP_MIN_INTERVAL", 600)
    _hook(worked, "session-recap", hook_event_name="Stop")
    assert _events(worked)[-1]["reason"] == "skip:debounce"
    assert _note_text(worked) == note
    # more work: the part below the recap is written again, not a second one
    monkeypatch.setattr(H, "RECAP_MIN_INTERVAL", 0)
    _more(worked, "и напиши об этом в канал")
    _hook(worked, "session-recap", hook_event_name="Stop")
    note = _note_text(worked)
    assert note.count(H._AFTER_RECAP) == 1 and note.count("## DECISIONS") == 1
    assert "откати вчерашний релиз" in note and "и напиши об этом в канал" in note
    assert f"model_transcript_bytes: {read}\n" in note


def _shown_after(env: dict, monkeypatch, recap: str) -> tuple[str, str]:
    """The note, and what the next session is shown of it: a model's recap
    with the work done after it below."""
    _fake_model(monkeypatch, recap)
    _hook(env, "session-recap", hook_event_name="SessionEnd")
    _more(env, f"откати вчерашний релиз, ключ {LEAK}")
    _hook(env, "session-recap", hook_event_name="Stop")
    note = _note_text(env)
    assert H._AFTER_RECAP in note
    return note, _hook(env, "session-history")


def test_the_next_session_is_shown_what_came_after_a_long_recap(worked, monkeypatch):
    """Review, round 4: the next session was shown the note's first 600
    characters, so below a long recap the part about the work done after it
    was on disk and in the index, and not in what the session read."""
    recap = "## DECISIONS\nreload, not restart.\n" + "\n".join(
        f"- decision {i}: " + "x" * 60 for i in range(40))
    note, shown = _shown_after(worked, monkeypatch, recap)
    assert len(note.split(H._AFTER_RECAP)[0]) > 2000
    assert "reload, not restart." in shown and "- decision 0: " in shown    # its beginning
    assert "- decision 39: " not in shown
    assert shown.count("AFTER THIS RECAP (mechanical)") == 1
    after = shown.split("AFTER THIS RECAP (mechanical)")[1]
    assert "откати вчерашний релиз" in after           # what was asked after the recap
    assert "_Mechanical recap" not in after            # the heading has said so
    assert not any(secret in shown for secret in SECRETS)
    # no longer than a note was shown before
    assert len(H._history_excerpt(note.split("\n---\n", 1)[1])) <= 600


def test_a_short_recap_with_work_after_it_is_shown_as_it_was(worked, monkeypatch):
    note, shown = _shown_after(worked, monkeypatch,
                               "## DECISIONS\nreload, not restart.\n" + "x" * 120)
    assert "reload, not restart." in shown and "AFTER THIS RECAP (mechanical)" in shown
    assert "откати вчерашний релиз" in shown


@pytest.mark.parametrize("body", [
    "", "short", "y" * 5000, "## DONE\n" + "line\n" * 400,
    "z" * 5000 + "\n## AFTER THIS RECAP (mechanical)\n" + "w" * 5000,
    "## AFTER THIS RECAP (mechanical)\n" + "w" * 5000,
    "a\n## AFTER THIS RECAP (mechanical)",
])
def test_what_is_shown_of_a_note_is_never_longer_than_it_was(body):
    shown = H._history_excerpt(body)
    assert len(shown) <= 600
    if "AFTER THIS RECAP" not in body:
        assert shown == body[:600]
    elif len(body) > 600:
        assert "## AFTER THIS RECAP (mechanical)" in shown


def test_a_models_note_with_nothing_after_it_stands_and_is_rate_limited(worked, monkeypatch):
    calls = _fake_model(monkeypatch, "## DECISIONS\nreload, not restart.\n" + "x" * 120)
    _hook(worked, "session-recap", hook_event_name="SessionEnd")
    models = _note_text(worked)
    H._recap_stamp(SID).unlink()            # the final recap's own, long ago
    monkeypatch.setattr(H, "RECAP_MIN_INTERVAL", 600)
    _hook(worked, "session-recap", hook_event_name="Stop")
    _hook(worked, "session-recap", hook_event_name="Stop")
    assert [e["reason"] for e in _events(worked)[-2:]] == ["skip:model-note-stands",
                                                          "skip:debounce"]
    assert _note_text(worked) == models and len(calls) == 1


def test_the_final_recap_with_no_slot_keeps_the_work_after_the_models_note(worked, monkeypatch):
    calls, models = _resumed(worked, monkeypatch, "откати вчерашний релиз")
    monkeypatch.setattr(H, "RECAP_FINAL_MIN_CALL", 10_000)
    held = _take_every_slot()
    try:
        _hook(worked, "session-recap", hook_event_name="SessionEnd")
    finally:
        for lock in held:
            H._release(lock)
    assert len(calls) == 1 and _events(worked)[-1]["reason"] == "skip:busy"
    note = _note_text(worked)
    assert "reload, not restart." in note and "откати вчерашний релиз" in note
    # a slot is free: the model reads the whole session and its note replaces both
    _hook(worked, "session-recap", hook_event_name="SessionEnd")
    assert len(calls) == 2 and H._AFTER_RECAP not in _note_text(worked)


def test_with_the_model_on_stop_a_final_recap_with_no_slot_still_leaves_a_note(
        worked, monkeypatch):
    """SKILLMEM_RECAP_STOP_MODEL=1 writes no mechanical note on Stop; through
    0.13.0 the final recap ran without a slot, so the session had its note."""
    monkeypatch.setenv("SKILLMEM_RECAP_STOP_MODEL", "1")
    calls = _fake_model(monkeypatch, "## DONE\n" + "x" * 150)
    monkeypatch.setattr(H, "RECAP_FINAL_MIN_CALL", 10_000)
    held = _take_every_slot()
    try:
        _hook(worked, "session-recap", hook_event_name="SessionEnd")
    finally:
        for lock in held:
            H._release(lock)
    assert calls == [] and _events(worked)[-1]["reason"] == "skip:busy"
    assert "recap: mechanical" in _note_text(worked)
    assert "Теперь добавь проверку health-страницы" in _note_text(worked)


def test_a_models_note_that_lands_first_is_not_replaced_by_the_mechanical_one(
        worked, monkeypatch):
    """The kind of the note on disk was looked at before the publish lock was
    taken: a model's recap of the same transcript, published in between, was
    overwritten by the list of requests."""
    real = H._mechanical_note
    name = f"session-{datetime.now().strftime('%Y-%m-%d')}-{SID.replace('-', '')[:12]}.md"

    def slow(path, *a):
        text = real(path, *a)
        size = Path(worked["transcript_path"]).stat().st_size
        (worked["memory"] / name).write_text(
            f"---\nname: x\nmetadata:\n  type: note\n  transcript_bytes: {size}\n---\n\n"
            "## DECISIONS\nthe model's own.\n", encoding="utf-8")
        return text

    worked["memory"].mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(H, "_mechanical_note", slow)
    _hook(worked, "session-recap", hook_event_name="Stop")
    assert _events(worked)[-1]["reason"] == "skip:model-note-stands"
    assert "the model's own." in _note_text(worked)
    assert "recap: mechanical" not in _note_text(worked)


def test_one_variable_brings_the_model_back_to_stop(worked, monkeypatch):
    monkeypatch.setenv("SKILLMEM_RECAP_STOP_MODEL", "1")
    calls = _fake_model(monkeypatch, "## DECISIONS\nreload, not restart.\n" + "x" * 120)
    _hook(worked, "session-recap", hook_event_name="Stop")
    assert len(calls) == 1
    note = _note_text(worked)
    assert "## DECISIONS" in note and "recap: mechanical" not in note
    assert "(mechanical)" not in json.dumps(_events(worked))


# --------------------------------------------------------------------------- #
# step 12: a resumed session is not briefed a second time
# --------------------------------------------------------------------------- #

@pytest.fixture
def briefed(recap_env) -> dict:
    conn = S.connect(recap_env["db"])
    S.upsert(conn, S.MemoryItem(slug="feedback-deploy-gate", kind="feedback",
                                title="Deploy only through the gate", body="No hotfixes."))
    # pinned: on the cycle line the briefing gives the text of pinned rules only,
    # the rest are named by the rules index
    conn.execute("UPDATE memory_items SET trusted_at = 1, trusted_by = 'owner', pinned = 1")
    conn.close()
    recap_env["memory"].mkdir()
    (recap_env["memory"] / "session-2026-12-09-abcd1234ffff.md").write_text(
        "---\nname: s\n---\n\n## DONE\nyesterday's recap\n", encoding="utf-8")
    return recap_env


def _inject(env: dict, stdin: str) -> str:
    result = CliRunner().invoke(cli_main, ["--db", str(env["db"]), "inject"], input=stdin,
                                catch_exceptions=False)
    assert result.exit_code == 0, result.output
    return result.output


@pytest.mark.parametrize("source", ["startup", "clear", "compact", "fork", "something-new", None])
def test_a_start_is_briefed_whatever_it_is_called(briefed, source):
    payload = {"hook_event_name": "SessionStart"}
    if source is not None:
        payload["source"] = source
    assert "feedback-deploy-gate" in _inject(briefed, json.dumps(payload))
    assert "yesterday's recap" in _hook(briefed, "session-history", **payload)


def test_a_resumed_session_gets_nothing_from_session_start(briefed):
    payload = {"hook_event_name": "SessionStart", "source": "resume"}
    assert _inject(briefed, json.dumps(payload)) == ""
    assert _hook(briefed, "session-history", **payload) == ""
    reasons = [(e["hook"], e["status"], e["reason"]) for e in _events(briefed)]
    assert reasons == [("inject", "skip", "skip:resume"),
                       ("session-history", "skip", "skip:resume")]


@pytest.mark.parametrize("stdin", ["", "not json", "[1, 2]", '{"source": 7}', "{}"])
def test_inject_by_hand_or_with_odd_input_is_as_before(briefed, stdin):
    assert "feedback-deploy-gate" in _inject(briefed, stdin)


@posix
def test_inject_does_not_wait_for_a_stdin_that_stays_open_and_silent(briefed):
    env = {**os.environ, "PYTHONPATH": str(ROOT), "SKILLMEM_DB": str(briefed["db"])}
    proc = subprocess.Popen(
        [sys.executable, "-P", "-c", "from skillmem.cli import main; main(['inject'])"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=ROOT)
    try:
        started = time.monotonic()
        out = proc.stdout.read()                # stdin is never written to or closed
        assert b"feedback-deploy-gate" in out and time.monotonic() - started < 4
        assert proc.wait(timeout=5) == 0
    finally:
        proc.kill()


def test_an_error_that_ended_the_transaction_is_the_one_reported(home):
    """SQLite rolls the whole transaction back by itself on some errors; the
    nested block then asked for its savepoint and reported "no such
    savepoint" in place of the error (macOS CI, 15.12.2026)."""
    conn = _conn(home)
    with pytest.raises(ValueError, match="the real one"):
        with S.tx(conn):
            with S.tx(conn):
                conn.execute("ROLLBACK")
                raise ValueError("the real one")
    assert not conn.in_transaction


@pytest.mark.parametrize("version, fixed", [
    ((3, 45, 1), False), ((3, 49, 1), False), ((3, 50, 4), False), ((3, 51, 2), False),
    ((3, 44, 6), True), ((3, 50, 7), True), ((3, 51, 3), True), ((3, 54, 1), True), ((4, 0, 0), True),
])
def test_which_sqlite_has_the_wal_reset_bug(version, fixed):
    assert S.wal_reset_fixed(version) is fixed


def test_where_the_bug_bites_an_import_holds_the_lock_once_it_writes(home, tmp_path, monkeypatch):
    conn = _conn(home)
    source = _memory_dir(tmp_path / "memory", 6)
    monkeypatch.setattr(MG, "_one_transaction", lambda: True)
    monkeypatch.setattr(MG.time, "sleep", lambda s: pytest.fail("let the lock go"))
    held = []
    real = MG.import_file
    monkeypatch.setattr(MG, "import_file", lambda c, p, **kw: (held.append(c.in_transaction), real(c, p, **kw))[1])
    first = MG.import_dir(conn, source)
    assert (first.inserted, first.updated, first.failed) == (6, 0, [])
    assert held == [False] + [True] * 5 and not conn.in_transaction
    other = S.connect(home / "memory.db")
    assert other.execute("SELECT count(*) FROM memory_items").fetchone()[0] == 6
    held.clear()
    written = conn.total_changes
    again = MG.import_dir(conn, source)                 # nothing to write: no lock at all
    assert (again.updated, conn.total_changes, held) == (6, written, [False] * 6)


def test_doctor_names_its_sqlite(home):
    out = CliRunner().invoke(cli_main, ["--db", str(home / "memory.db"), "doctor"])
    assert json.loads(out.output)["sqlite"]["version"]


def test_the_watchdog_claims_the_line_before_it_kills_the_child(home, monkeypatch):
    """Killed first, the child woke the hook, and the hook's "model-failed
    rc=-9" was the line, or no line was (macOS CI, 16.12.2026: 12 runs of 25)."""
    import threading
    event = H._event_begin("session-recap")
    seen = []
    monkeypatch.setattr(H, "_kill_children", lambda: seen.append(event["once"].locked()))
    monkeypatch.setattr(H.os, "_exit", lambda code: seen.append("exit"))
    H._watchdog_exit(event, 2, threading.Lock(), from_signal=False)
    assert seen == [True, "exit"]
    H._event_end(event)                                  # the hook, woken by the kill
    (line,) = (home / "state" / "skillmem" / "hooks.log").read_text().splitlines()
    assert json.loads(line)["reason"] == "watchdog after 2s"
