"""The hook log: one final event per invocation, and `hooks-status` over it.

A failure is the event's status. The old TSV log had no status, so the report
searched each line for "timeout"/"failed"/"error" and counted a slug such as
`skill-retry-on-timeout` as a failed hook; a recap timeout wrote two lines and
an early exit wrote none.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from skillmem import hooks as H
from skillmem import storage as S
from skillmem.cli import main as cli_main

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def log(memhome: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    path = tmp_path / "hooks.log"
    monkeypatch.setenv("SKILLMEM_HOOK_LOG", str(path))
    return path


@pytest.fixture
def db(memhome: Path, log: Path) -> Path:
    path = memhome / "memory.db"
    conn = S.connect(path)
    S.init_schema(conn)
    S.upsert(conn, S.MemoryItem(
        slug="skill-retry-on-timeout", kind="skill",
        title="Retry the deployment request on timeout",
        body="trigger: deployment request timeout; steps: retry with backoff."))
    conn.commit()
    conn.close()
    return path


def _hook(db: Path, name: str, payload: dict) -> str:
    result = CliRunner().invoke(cli_main, ["--db", str(db), "hook", name],
                                input=json.dumps(payload), catch_exceptions=False)
    assert result.exit_code == 0, result.output
    return result.output


def _events(log: Path) -> list[dict]:
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def _events_by_newline(log: Path) -> list[dict]:
    return [json.loads(line) for line in log.read_text(encoding="utf-8").split("\n") if line]


def _status(*args: str) -> dict:
    out = CliRunner().invoke(cli_main, ["hooks-status", "--format", "json", *args],
                             catch_exceptions=False)
    assert out.exit_code == 0, out.output
    return json.loads(out.output)


def _recap_payload(tmp_path: Path, **extra) -> dict:
    proj = tmp_path / "projects" / "-Users-someone"
    proj.mkdir(parents=True, exist_ok=True)
    transcript = proj / "sess.jsonl"
    transcript.write_text("\n".join(
        json.dumps({"type": "user", "message": {"content": [
            {"type": "text", "text": f"question number {i} about deployment"}]}})
        for i in range(25)) + "\n", encoding="utf-8")
    return {"session_id": "abcd1234-ffff-0000-1111-222233334444",
            "transcript_path": str(transcript), **extra}


def _model(monkeypatch, *, raises=None, rc=0, stdout=None):
    calls = []

    def run(*a, **kw):
        calls.append(1)
        if raises is not None:
            raise raises
        text = stdout if stdout is not None else "## DONE\n" + "x" * 150
        return SimpleNamespace(stdout=text.encode(), returncode=rc, stderr=b"")

    monkeypatch.setattr(H.shutil, "which", lambda *_: "/fake/claude")
    monkeypatch.setattr(H.subprocess, "run", run)
    return calls


# --------------------------------------------------------------------------- #
# the log
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("name,payload,status", [
    ("auto-recall", {"session_id": "s1", "hook_event_name": "UserPromptSubmit",
                     "prompt": "retry the deployment request on timeout"}, "ok"),
    ("auto-recall", {"session_id": "s1", "prompt": "hi"}, "skip"),
    ("tool-recall", {"session_id": "s1", "tool_name": "Read",
                     "tool_input": {"file_path": "/x"}}, "skip"),
    ("tool-recall", {"session_id": "s1", "tool_name": "Bash",
                     "tool_input": {"command": "zzzzqqq xxxyyy"}}, "empty"),
    ("verify-gate", {"prompt": "nothing time-sensitive here"}, "empty"),
    ("verify-gate", {"prompt": "what is the latest version?"}, "ok"),
    ("session-history", {"transcript_path": "/absent/x.jsonl"}, "skip"),
    ("test-witness", {"hook_event_name": "PostToolUse", "tool_name": "Bash",
                      "tool_input": {"command": "pytest -q"}, "tool_response": {}}, "ok"),
    ("test-witness", {"hook_event_name": "PostToolUse", "tool_name": "Bash",
                      "tool_input": {"command": "ls"}, "tool_response": {}}, "skip"),
    ("pending-rules", {"session_id": "s1"}, "skip"),
    ("session-recap", {"session_id": "s1"}, "skip"),
])
def test_every_invocation_writes_one_final_event(db, log, name, payload, status):
    _hook(db, name, payload)
    events = _events(log)
    assert len(events) == 1, events
    ev = events[0]
    assert ev["hook"] == name and ev["status"] == status, ev
    assert len(ev["id"]) >= 8 and isinstance(ev["ms"], int) and ev["ms"] >= 0
    assert isinstance(ev["reason"], str) and ev["ts"]
    if status == "skip":
        assert ev["reason"], "a skip says why"


def test_event_ids_differ_and_carry_session_and_hook_event(db, log):
    payload = {"session_id": "abcd1234-ffff", "hook_event_name": "UserPromptSubmit",
               "prompt": "retry the deployment request on timeout"}
    _hook(db, "auto-recall", payload)
    _hook(db, "auto-recall", payload)
    a, b = _events(log)
    assert a["id"] != b["id"]
    assert a["session"] == "abcd1234" and a["event"] == "UserPromptSubmit"
    assert "skill-retry-on-timeout" in a["slugs"] and a["n"] >= 1


def test_recap_timeout_is_one_failure(db, log, tmp_path, monkeypatch):
    _model(monkeypatch, raises=subprocess.TimeoutExpired("claude", 35))
    _hook(db, "session-recap", _recap_payload(tmp_path, hook_event_name="Stop"))
    events = _events(log)
    assert len(events) == 1, "one timeout was logged as two lines"
    assert events[0]["status"] == "failed" and events[0]["reason"].startswith("timeout")
    assert events[0]["event"] == "Stop"
    report = _status()
    assert report["hooks"]["session-recap"]["failed"] == 1
    assert report["hooks"]["session-recap"]["runs"] == 1


def test_recap_outcomes_have_a_status(db, log, tmp_path, monkeypatch):
    payload = _recap_payload(tmp_path, hook_event_name="Stop")
    calls = _model(monkeypatch)
    _hook(db, "session-recap", payload)                      # written
    _hook(db, "session-recap", payload)                      # debounced: no model call
    _hook(db, "session-recap", {**payload, "hook_event_name": "SessionEnd"})
    assert len(calls) == 2
    stop, debounced, final = _events(log)
    assert (stop["status"], stop["event"]) == ("ok", "Stop")
    assert debounced["status"] == "skip" and debounced["reason"].startswith("skip:debounce")
    assert (final["status"], final["event"]) == ("ok", "SessionEnd")
    by_event = _status()["hooks"]["session-recap"]["by_event"]
    assert by_event["Stop"] == {"runs": 2, "failed": 0}
    assert by_event["SessionEnd"] == {"runs": 1, "failed": 0}


def test_model_error_is_a_failure(db, log, tmp_path, monkeypatch):
    _model(monkeypatch, rc=1, stdout="Error: usage limit reached. " * 20)
    _hook(db, "session-recap", _recap_payload(tmp_path))
    (ev,) = _events(log)
    assert ev["status"] == "failed" and "rc=1" in ev["reason"]


def test_a_recap_that_cannot_run_is_a_failure_not_a_skip(db, log, tmp_path, monkeypatch):
    """No `claude` on PATH is a hook that silently stopped working."""
    monkeypatch.setattr(H.shutil, "which", lambda *_: None)
    _hook(db, "session-recap", _recap_payload(tmp_path))
    (ev,) = _events(log)
    assert (ev["status"], ev["reason"]) == ("failed", "skip:no-claude-cli")


def test_a_crashing_hook_is_a_failed_event(db, log, monkeypatch):
    def boom(*a, **kw):
        raise RuntimeError("secret detail that must not reach the log")

    monkeypatch.setattr(H, "_recall_sections", boom)
    out = _hook(db, "auto-recall", {"session_id": "s1",
                                    "prompt": "retry the deployment request"})
    assert out == ""
    (ev,) = _events(log)
    assert ev["status"] == "failed" and ev["reason"] == "error RuntimeError"
    assert "secret" not in log.read_text(encoding="utf-8")


@pytest.mark.parametrize("name,payload", [
    ("auto-recall", {"session_id": "s1", "prompt": "retry the deployment request"}),
    ("tool-recall", {"session_id": "s1", "tool_name": "Bash",
                     "tool_input": {"command": "retry deployment request"}}),
])
def test_a_search_that_fails_is_not_an_empty_result(db, log, monkeypatch, name, payload):
    """The composer swallows a failed query so one bad row cannot silence the
    rest. With every query failing, the hook showed nothing and logged `empty`."""
    def broken(*a, **kw):
        raise S.sqlite3.DatabaseError("database disk image is malformed")

    monkeypatch.setattr(S, "search", broken)
    monkeypatch.setattr(S, "recall_skills", broken)
    assert _hook(db, name, payload) == ""
    (ev,) = _events(log)
    assert (ev["status"], ev["reason"]) == ("failed", "error search DatabaseError")
    assert "malformed" not in log.read_text(encoding="utf-8")


def test_a_partly_failing_search_still_counts_what_it_showed(db, log, monkeypatch):
    def broken(*a, **kw):
        raise RuntimeError("x")

    monkeypatch.setattr(S, "search", broken)             # feedback fails, skills answer
    out = _hook(db, "auto-recall", {"session_id": "s1",
                                    "prompt": "retry the deployment request on timeout"})
    assert "skill-retry-on-timeout" in out
    (ev,) = _events(log)
    assert ev["status"] == "ok" and ev["search_errors"] == 2


def test_an_error_after_the_hook_named_its_outcome_is_a_failure(db, log, monkeypatch):
    def boom(*a, **kw):
        raise OSError("x")

    monkeypatch.setattr(H, "_emit", boom)
    _hook(db, "auto-recall", {"session_id": "s1",
                              "prompt": "retry the deployment request on timeout"})
    (ev,) = _events(log)
    assert (ev["status"], ev["reason"]) == ("failed", "error OSError")


def test_manual_recap_writes_one_event(db, log, tmp_path, monkeypatch):
    _model(monkeypatch, rc=1)
    payload = _recap_payload(tmp_path)
    result = CliRunner().invoke(cli_main, ["recap", payload["transcript_path"]])
    assert result.exit_code != 0
    (ev,) = _events(log)
    assert (ev["hook"], ev["event"], ev["status"]) == ("session-recap", "Manual", "failed")


def test_log_rotation_keeps_whole_events(log, monkeypatch):
    monkeypatch.setattr(H, "HOOK_LOG_MAX_BYTES", 2000)
    monkeypatch.setattr(H, "HOOK_LOG_KEEP_LINES", 5)
    for _ in range(40):
        H._event_end(H._event_begin("verify-gate"), "empty")
    events = _events(log)                       # every line still parses
    assert 5 <= len(events) < 40


def test_rotation_waits_for_the_log_lock(log, monkeypatch):
    """Rotation replaces the file: done while another hook appends, it lost
    that hook's line. Under another's lock a hook appends and does not rotate."""
    monkeypatch.setattr(H, "HOOK_LOG_MAX_BYTES", 100)
    monkeypatch.setattr(H, "HOOK_LOG_KEEP_LINES", 2)
    monkeypatch.setattr(H.time, "sleep", lambda *_: None)
    log.write_text("".join(f"old line {i} {'x' * 40}\n" for i in range(10)), encoding="utf-8")
    held = H._try_lock(log.with_name(log.name + ".lock"))        # another hook, mid-append
    assert held is not None
    H._append_log("mine")
    assert log.read_text(encoding="utf-8").splitlines()[-1] == "mine"
    assert len(log.read_text(encoding="utf-8").splitlines()) == 11, "rotated under the lock"
    held.close()
    H._append_log("next")
    assert log.read_text(encoding="utf-8").splitlines() == ["old line 9 " + "x" * 40,
                                                            "mine", "next"]


def test_a_hook_survives_a_failing_event_id(db, log, monkeypatch):
    def no_entropy(n):
        raise OSError("no entropy")

    monkeypatch.setattr(H.os, "urandom", no_entropy)
    out = _hook(db, "verify-gate", {"prompt": "what is the latest version?"})
    assert "VERIFY GATE" in out
    out = _hook(db, "verify-gate", {"prompt": "what is the latest version?"})
    first, second = _events(log)
    assert first["status"] == "ok" and first["id"] and first["id"] != second["id"]


def test_a_disabled_recap_leaves_without_reading_stdin(db, log, monkeypatch):
    monkeypatch.setenv("SKILLMEM_NO_RECAP", "1")
    monkeypatch.setattr(H, "_read_input", lambda: pytest.fail("waited for stdin"))
    _hook(db, "session-recap", {"session_id": "s1"})
    (ev,) = _events(log)
    assert (ev["status"], ev["reason"]) == ("skip", "skip:disabled")


def test_the_alarm_exits_even_when_the_timer_got_there_first(monkeypatch):
    """Both fire at the limit. The alarm's handler used to return when the timer
    thread held the lock; back in a regex holding the GIL, nothing exited."""
    import threading
    exits, naps = [], []
    monkeypatch.setattr(H.os, "_exit", lambda code: exits.append(code))
    monkeypatch.setattr(H.time, "sleep", lambda s: naps.append(s))
    dying = threading.Lock()
    assert dying.acquire(blocking=False)             # the timer thread is reporting
    event = H._event_begin("verify-gate")
    try:
        H._watchdog_exit(event, 5, dying, from_signal=False)   # a second timer: nothing
        assert exits == []
        H._watchdog_exit(event, 5, dying, from_signal=True)
        assert exits == [0] and naps, "the alarm returned without exiting"
    finally:
        H._event_forget(event)


def test_the_watchdog_exits_when_it_cannot_report(monkeypatch):
    import threading

    class Exited(BaseException):
        pass

    def exit_(code):
        raise Exited

    def no_threads(self):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(H.os, "_exit", exit_)
    monkeypatch.setattr(threading.Thread, "start", no_threads)
    event = H._event_begin("verify-gate")
    try:
        with pytest.raises(Exited):
            H._watchdog_exit(event, 5, threading.Lock(), from_signal=False)
    finally:
        H._event_forget(event)


def test_the_hook_cannot_rename_a_watchdog_kill(log, monkeypatch):
    """The hook still runs while the watchdog writes its line."""
    event = H._event_begin("auto-recall")
    real = H.datetime

    class Clock:                      # the hook gets a turn as the line is being built
        @staticmethod
        def now():
            H._outcome("ok")
            return real.now()

    monkeypatch.setattr(H, "datetime", Clock)
    try:
        H._event_end(event, "failed", "watchdog after 5s")
    finally:
        H._event_forget(event)
    (ev,) = _events(log)
    assert (ev["status"], ev["reason"]) == ("failed", "watchdog after 5s")


def test_rotation_keeps_a_line_with_a_unicode_line_separator(log, monkeypatch):
    monkeypatch.setattr(H, "HOOK_LOG_MAX_BYTES", 10)
    H._outcome("ok")
    for _ in range(3):
        event = H._event_begin("tool-recall")
        H._outcome("skip", "skip:other-tool", tool="a\u2028b")
        H._event_end(event)
        H._event_forget(event)
    assert [e["tool"] for e in _events_by_newline(log)] == ["a\u2028b"] * 3


def test_the_watchdog_line_does_not_end_the_invocation(db, log, tmp_path):
    """The watchdog writes while the hook still runs: a recap starting in that
    half second must not take itself for `skillmem recap` and log a second event."""
    event = H._event_begin("session-recap")
    try:
        H._event_end(event, "failed", "watchdog after 50s")
        assert H.run_recap({"session_id": "s1"}) == "skip:no-transcript"
    finally:
        H._event_forget(event)
    (ev,) = _events(log)
    assert ev["reason"] == "watchdog after 50s"


@pytest.mark.skipif(sys.platform == "win32", reason="no SIGALRM on Windows")
def test_the_watchdog_kill_is_a_failed_event(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("SKILLMEM_", "MEM_", "XDG_"))}
    env.update(HOME=str(home), SKILLMEM_HOME=str(home / "store"),
               SKILLMEM_STATE_DIR=str(home / "state"), PYTHONPATH=str(ROOT),
               SKILLMEM_VERIFY_PATTERN="(a+)+$")
    result = subprocess.run(
        [sys.executable, "-P", "-m", "skillmem.cli", "hook", "verify-gate"],
        input=json.dumps({"prompt": "a" * 32 + "!", "session_id": "stalled1"}).encode(),
        capture_output=True, env=env, cwd=ROOT, timeout=8)
    assert result.returncode == 0 and result.stdout == b""
    (ev,) = _events(home / "state" / "hooks.log")
    assert ev["hook"] == "verify-gate" and ev["status"] == "failed"
    assert ev["reason"].startswith("watchdog") and ev["ms"] >= 4000


# --------------------------------------------------------------------------- #
# hooks-status
# --------------------------------------------------------------------------- #

def _write(log: Path, *lines) -> None:
    log.write_text("".join(
        (json.dumps(line) if isinstance(line, dict) else line) + "\n" for line in lines),
        encoding="utf-8")


def _ev(ts: str, hook: str, status: str, reason: str = "", **more) -> dict:
    return {"v": 1, "ts": ts, "id": os.urandom(6).hex(), "hook": hook, "event": "",
            "session": "abcd1234", "status": status, "reason": reason, "ms": 12, **more}


def test_a_failure_is_the_status_not_a_word_in_the_line(db, log):
    """The slug `skill-retry-on-timeout` used to count as a failed hook."""
    _hook(db, "auto-recall", {"session_id": "s1",
                              "prompt": "retry the deployment request on timeout"})
    _hook(db, "tool-recall", {"session_id": "s1", "tool_name": "Bash",
                              "tool_input": {"command": "deployment request failed error"}})
    assert "timeout" in log.read_text(encoding="utf-8")
    hooks = _status()["hooks"]
    assert hooks["auto-recall"]["failed"] == 0 and hooks["auto-recall"]["ok"] == 1
    assert hooks["tool-recall"]["failed"] == 0


def test_status_counts_by_status_and_shows_the_window(log, monkeypatch, tmp_path):
    monkeypatch.setenv("SKILLMEM_STATE_DIR", str(tmp_path / "state"))
    _write(log,
           _ev("2026-11-27T10:00:00.000+03:00", "auto-recall", "ok", "emitted"),
           _ev("2026-11-27T10:01:00.000+03:00", "auto-recall", "empty"),
           _ev("2026-11-27T10:02:00.000+03:00", "auto-recall", "skip", "skip:short-prompt"),
           _ev("2026-11-27T10:03:00.000+03:00", "session-recap", "failed",
               "timeout after 35s", event="Stop", ms=35012),
           _ev("2026-11-27T10:04:00.000+03:00", "session-recap", "ok", event="SessionEnd"))
    report = _status()
    assert report["window"] == {
        "from": "2026-11-27T10:00:00.000+03:00", "to": "2026-11-27T10:04:00.000+03:00",
        "events": 5, "legacy_lines": 0, "unreadable_lines": 0,
        "lines_read": 5, "lines_in_log": 5}
    auto = report["hooks"]["auto-recall"]
    assert (auto["runs"], auto["ok"], auto["empty"], auto["skipped"], auto["failed"]) \
        == (3, 1, 1, 1, 0)
    recap = report["hooks"]["session-recap"]
    assert (recap["runs"], recap["failed"], recap["last_status"]) == (2, 1, "ok")
    assert recap["last_failure"]["reason"] == "timeout after 35s"
    assert recap["by_event"] == {"Stop": {"runs": 1, "failed": 1},
                                 "SessionEnd": {"runs": 1, "failed": 0}}

    text = CliRunner().invoke(cli_main, ["hooks-status"], catch_exceptions=False).output
    assert "window: 2026-11-27T10:00:00.000+03:00 .. 2026-11-27T10:04:00.000+03:00" in text
    assert "events=5" in text
    assert "failed=1" in text and "timeout after 35s" in text


def test_the_window_is_what_was_read(log, monkeypatch, tmp_path):
    monkeypatch.setenv("SKILLMEM_STATE_DIR", str(tmp_path / "state"))
    _write(log, *(_ev(f"2026-11-27T10:{i:02d}:00.000+03:00", "auto-recall", "ok")
                  for i in range(10)))
    window = _status("--lines", "4")["window"]
    assert window["events"] == 4 and window["lines_in_log"] == 10
    assert window["from"] == "2026-11-27T10:06:00.000+03:00"
    text = CliRunner().invoke(cli_main, ["hooks-status", "--lines", "4"]).output
    assert "last 4 of 10 lines" in text


def test_old_format_lines_are_counted_not_judged(log, monkeypatch, tmp_path):
    """A pre-0.14 line has no status and no one-line-per-run guarantee."""
    monkeypatch.setenv("SKILLMEM_STATE_DIR", str(tmp_path / "state"))
    _write(log,
           "2026-09-14T10:00:00\tauto-recall\tabcd1234\t42\t1\tskill-retry-on-timeout\t900",
           "2026-09-14T10:01:00\tsession-recap\tabcd1234\ttimeout after 35s",
           "2026-09-14T10:01:00\tsession-recap\tabcd1234\tempty/failed rc=-1 len=0",
           _ev("2026-11-27T10:00:00.000+03:00", "auto-recall", "ok"),
           "{not json")
    report = _status()
    assert report["window"]["events"] == 1 and report["window"]["legacy_lines"] == 3
    assert report["window"]["unreadable_lines"] == 1
    assert report["window"]["from"] == "2026-11-27T10:00:00.000+03:00"
    assert set(report["hooks"]) == {"auto-recall"}
    assert report["hooks"]["auto-recall"]["runs"] == 1
    assert report["legacy"] == {
        "from": "2026-09-14T10:00:00", "to": "2026-09-14T10:01:00",
        "hooks": {"auto-recall": {"lines": 1, "last": "2026-09-14T10:00:00"},
                  "session-recap": {"lines": 2, "last": "2026-09-14T10:01:00"}}}
    text = CliRunner().invoke(cli_main, ["hooks-status"], catch_exceptions=False).output
    assert "lines=2" in text and "line counts" in text
    assert "failed=1" not in text and "failed=2" not in text


def test_a_log_with_nothing_readable_says_so(log, monkeypatch, tmp_path):
    monkeypatch.setenv("SKILLMEM_STATE_DIR", str(tmp_path / "state"))
    _write(log, "{not json", "neither is this")
    text = CliRunner().invoke(cli_main, ["hooks-status"], catch_exceptions=False).output
    assert "events=0" in text and "all 2 lines" in text
    assert "unreadable lines: 2" in text


def test_status_counts_the_ledgers_recall_writes(db, log):
    _hook(db, "auto-recall", {"session_id": "s1",
                              "prompt": "retry the deployment request on timeout"})
    assert _status()["ledgers"] == 1


def test_status_escapes_what_the_log_says(log, monkeypatch, tmp_path):
    monkeypatch.setenv("SKILLMEM_STATE_DIR", str(tmp_path / "state"))
    _write(log, _ev("2026\x1b[2J", "auto\x1b[31m", "ok\x1b[0m", "why\x1b[1m", event="E\x1b"),
           "2026\x1b[2J\tname\x1b[31m\tx")
    text = CliRunner().invoke(cli_main, ["hooks-status"], catch_exceptions=False).output
    assert "\x1b" not in text


def test_lines_must_be_positive(log):
    assert CliRunner().invoke(cli_main, ["hooks-status", "--lines", "0"]).exit_code == 2


def test_the_window_is_by_time_not_by_line_order(log, monkeypatch, tmp_path):
    monkeypatch.setenv("SKILLMEM_STATE_DIR", str(tmp_path / "state"))
    _write(log, _ev("2026-11-27T10:05:00.000+03:00", "auto-recall", "ok"),
           _ev("2026-11-27T10:04:59.990+03:00", "tool-recall", "ok"))
    window = _status()["window"]
    assert window["from"] == "2026-11-27T10:04:59.990+03:00"
    assert window["to"] == "2026-11-27T10:05:00.000+03:00"


def test_a_lone_session_end_is_named(log, monkeypatch, tmp_path):
    monkeypatch.setenv("SKILLMEM_STATE_DIR", str(tmp_path / "state"))
    _write(log, _ev("2026-11-27T10:05:00.000+03:00", "session-recap", "ok",
                    event="SessionEnd"))
    text = CliRunner().invoke(cli_main, ["hooks-status"], catch_exceptions=False).output
    assert "SessionEnd: runs=1 failed=0" in text


def test_a_hook_runs_when_its_watchdog_thread_cannot_start(log, monkeypatch):
    """No thread to be had is not a reason to fail the session's hook."""
    import threading

    import click

    def no_threads(self):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading.Timer, "start", no_threads)

    @click.command("verify-gate", cls=H.HookCommand)
    def hook():
        click.echo("shown")

    result = CliRunner().invoke(hook, [], catch_exceptions=False)
    assert result.exit_code == 0 and result.output == "shown\n"
    assert [ev["status"] for ev in _events(log)] == ["ok"]
