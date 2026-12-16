"""A witnessed test run backs one confirmation, in the session that ran it;
`diff_accepted` / `user_confirmed` over MCP are the agent's word."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time

import pytest
from click.testing import CliRunner

from skillmem import cli, storage as S

SESSION = "0f8fad5b-d9cb-469f-a165-70867728950e"
OTHER = "0c1d2e3f-0000-4000-8000-aaaaaaaaaaaa"


@pytest.fixture
def mcp(memhome, monkeypatch):
    from skillmem import mcp_server as m
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION)
    m._CONN = None
    for slug, about in (("skill-x", "reload nginx gracefully"), ("skill-y", "rotate postgres backups")):
        made = json.loads(m.TOOL_HANDLERS["mem_learn"](
            {"slug": slug, "title": about, "trigger": about, "steps": about,
             "outcome": "success"})[0].text)
        assert made.get("ok"), made
    yield m
    m._CONN.close()
    m._CONN = None


def _reinforce(mcp, slug: str = "skill-x", evidence: str = "test_passed") -> dict:
    return json.loads(mcp.TOOL_HANDLERS["mem_reinforce"](
        {"slug": slug, "evidence": evidence})[0].text)


def _run(session: str | None = SESSION, run: str | None = "toolu_01", command: str = "pytest -q"):
    """What Claude Code 2.1.318 hands a PostToolUse hook after a Bash call."""
    payload = {"hook_event_name": "PostToolUse", "tool_name": "Bash",
               "tool_input": {"command": command},
               "tool_response": {"stdout": "", "stderr": "", "interrupted": False}}
    if session is not None:
        payload["session_id"] = session
    if run is not None:
        payload["tool_use_id"] = run
    result = CliRunner().invoke(cli.main, ["hook", "test-witness"], input=json.dumps(payload))
    assert result.exit_code == 0 and not result.output


def _row(slug: str = "skill-x") -> dict:
    conn = S.connect()
    try:
        return dict(conn.execute(
            "SELECT strength, confirmed_count, access_count FROM memory_items WHERE slug = ?",
            (slug,)).fetchone())
    finally:
        conn.close()


# --- one run, one confirmation ------------------------------------------------

def test_one_run_counts_once(mcp):
    _run()
    first = _reinforce(mcp)
    assert first["evidence"] == "test_passed" and first["confirmed_count"] == 1
    again = _reinforce(mcp)
    assert again["evidence"] == "self_report" and "already" in again["warning"]
    assert again["strength"] == first["strength"] and again["confirmed_count"] == 1
    assert _row()["confirmed_count"] == 1 and _row()["access_count"] == 2


def test_one_run_does_not_confirm_a_second_skill(mcp):
    _run()
    assert _reinforce(mcp, "skill-x")["confirmed_count"] == 1
    second = _reinforce(mcp, "skill-y")
    assert second["evidence"] == "self_report" and second["strength"] == 1.0
    assert _row("skill-y")["confirmed_count"] == 0


def test_two_runs_back_two_confirmations_and_no_third(mcp):
    _run(run="toolu_01")
    _run(run="toolu_02")
    assert _reinforce(mcp)["confirmed_count"] == 1
    assert _reinforce(mcp)["confirmed_count"] == 2
    third = _reinforce(mcp)
    assert third["evidence"] == "self_report" and third["confirmed_count"] == 2


def test_the_same_run_reported_twice_is_one_run(mcp):
    _run(run="toolu_01")
    _run(run="toolu_01")
    assert _reinforce(mcp)["evidence"] == "test_passed"
    assert _reinforce(mcp)["evidence"] == "self_report"


def test_runs_without_an_id_are_still_single_use(mcp):
    _run(run=None)
    assert _reinforce(mcp)["evidence"] == "test_passed"
    assert _reinforce(mcp)["evidence"] == "self_report"
    _run(run=None)
    assert _reinforce(mcp)["confirmed_count"] == 2


def test_a_spent_run_stays_spent_for_a_new_server(mcp):
    _run()
    assert _reinforce(mcp)["evidence"] == "test_passed"
    mcp._CONN.close()
    mcp._CONN = None                      # the MCP server restarted
    assert _reinforce(mcp)["evidence"] == "self_report"


def test_the_response_names_the_run_it_spent(mcp):
    _run(run="toolu_77")
    assert _reinforce(mcp)["evidence_id"] == "toolu_77"
    assert "evidence_id" not in _reinforce(mcp)


# --- the session ----------------------------------------------------------------

def test_a_run_in_another_session_does_not_count(mcp):
    _run(session=OTHER)
    result = _reinforce(mcp)
    assert result["evidence"] == "self_report" and result["strength"] == 1.0
    assert "another session" in result["warning"]
    assert _row()["confirmed_count"] == 0


def test_the_other_session_keeps_its_run(mcp, monkeypatch):
    _run(session=OTHER)
    assert _reinforce(mcp)["evidence"] == "self_report"
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", OTHER)
    assert _reinforce(mcp)["evidence"] == "test_passed"


def test_a_server_that_knows_no_session_cannot_take_a_sessions_run(mcp, monkeypatch):
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID")
    _run(session=SESSION)
    result = _reinforce(mcp)
    assert result["evidence"] == "self_report" and "session" in result["warning"]


def test_a_run_the_harness_gave_no_session_backs_any_server(mcp):
    _run(session=None)
    assert _reinforce(mcp)["evidence"] == "test_passed"
    assert _reinforce(mcp)["evidence"] == "self_report"


def test_each_session_spends_its_own_run(mcp, monkeypatch):
    _run(session=OTHER, run="toolu_other")
    _run(session=SESSION, run="toolu_mine")
    assert _reinforce(mcp)["evidence_id"] == "toolu_mine"
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", OTHER)
    assert _reinforce(mcp, "skill-y")["evidence_id"] == "toolu_other"


# --- the window, per run ----------------------------------------------------------

def _write_witness(*records: dict) -> None:
    S.witness_path().write_text("".join(json.dumps(r) + "\n" for r in records))


@pytest.mark.parametrize("offset", [-S.WITNESS_TTL_SECONDS - 60, 3600], ids=["expired", "future"])
def test_an_old_run_in_a_fresh_file_does_not_count(mcp, offset):
    _write_witness({"id": "toolu_old", "session": SESSION, "at": int(time.time()) + offset})
    assert S.witnessed_pass()             # the file itself is fresh
    assert _reinforce(mcp)["evidence"] == "self_report"


@pytest.mark.parametrize("text", [
    "", "\n\n", "not json\n", "[]\n", '{"id": 5, "at": 1}\n', '{"id": "a"}\n',
    '{"id": "a", "at": "now"}\n', '{"id": "", "at": 0}\n', "\x00\xff garbage",
    '{"id": "a", "session": 7, "at": %d}\n' % int(time.time()),
    '{"id": "a", "session": "%s", "at": true}\n' % SESSION,
], ids=repr)
def test_a_witness_file_that_names_no_run_backs_nothing(mcp, text):
    S.witness_path().write_bytes(text.encode("latin-1"))
    result = _reinforce(mcp)
    assert result["evidence"] == "self_report" and result["strength"] == 1.0


def test_runs_inside_the_window_are_never_dropped(memhome):
    ids = [f"toolu_{i:040d}" for i in range(400)]
    for rid in ids:
        S.record_test_run(run_id=rid, session_id=SESSION)
    assert S.witness_path().stat().st_size > S.WITNESS_MAX_BYTES     # past the rewrite mark
    assert sorted(r.id for r in S.witnessed_runs()) == ids


def test_expired_runs_go_when_the_file_is_large(memhome):
    old = int(time.time()) - S.WITNESS_TTL_SECONDS - 60
    _write_witness(*({"id": f"toolu_old_{i:040d}", "session": SESSION, "at": old}
                     for i in range(400)))
    S.record_test_run(run_id="toolu_new", session_id=SESSION)
    assert S.witness_path().stat().st_size < 200
    assert [r.id for r in S.witnessed_runs()] == ["toolu_new"]


def test_hooks_finishing_together_all_keep_their_runs(memhome, monkeypatch):
    monkeypatch.setattr(S, "WITNESS_LOCK_WAIT_SECONDS", 30.0)   # a loaded machine
    then = time.time() - S.WITNESS_TTL_SECONDS - 60
    _write_witness({"id": "toolu_old", "session": SESSION, "at": int(then)})
    os.utime(S.witness_path(), (then, then))          # every first writer rewrites
    barrier, errors = threading.Barrier(8), []

    def write(n: int) -> None:
        try:
            barrier.wait(timeout=10)
            for i in range(60):                        # and past the size mark again
                S.record_test_run(run_id=f"toolu_{n}_{i:040d}", session_id=SESSION)
        except Exception as exc:          # pragma: no cover - reported below
            errors.append(exc)

    threads = [threading.Thread(target=write, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not errors
    assert len(S.witnessed_runs()) == 480
    assert [p.name for p in memhome.iterdir() if p.name.endswith(".tmp")] == []


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes and FIFOs")
def test_the_witness_file_is_the_owners_to_read(memhome):
    S.record_test_run(run_id="toolu_01", session_id=SESSION)
    assert S.witness_path().stat().st_mode & 0o077 == 0


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes and FIFOs")
def test_a_witness_file_others_could_read_is_made_private(memhome):
    S.witness_path().touch()                           # as the hook before run ids made it
    os.chmod(S.witness_path(), 0o644)
    S.record_test_run(run_id="toolu_01", session_id=SESSION)
    assert S.witness_path().stat().st_mode & 0o077 == 0
    assert S.witness_path().with_name(S.witness_path().name + ".lock").stat().st_mode & 0o077 == 0
    assert [r.id for r in S.witnessed_runs()] == ["toolu_01"]


def test_more_live_runs_than_the_old_read_limit_are_all_kept(memhome):
    ids = [f"toolu_{i:0100d}" for i in range(1500)]            # ~250 KB
    now = int(time.time())
    _write_witness(*({"id": rid, "session": SESSION, "at": now} for rid in ids))
    S.record_test_run(run_id="toolu_new", session_id=SESSION)   # rewrites: over the size mark
    assert sorted(r.id for r in S.witnessed_runs()) == sorted(ids + ["toolu_new"])


@pytest.mark.parametrize("pad", [0, 400], ids=["appended", "rewritten"])
def test_an_event_delivered_again_does_not_make_the_run_newer(memhome, pad):
    now = int(time.time())
    _write_witness({"id": "toolu_01", "session": SESSION, "at": now - 120},
                   *({"id": f"toolu_old_{i:040d}", "session": SESSION, "at": 1} for i in range(pad)))
    os.chmod(S.witness_path(), 0o600)
    before = S.witness_path().read_text()
    S.record_test_run(run_id="toolu_01", session_id=SESSION)
    assert S.witness_path().read_text().startswith(before) is (pad == 0)
    assert S.witnessed_runs() == [S.WitnessedRun("toolu_01", SESSION, now - 120)]


def test_a_repeat_does_not_carry_a_run_past_its_window(mcp):
    """Seen, the skill changed, delivered again, and asked for after the first
    line expired: the repeat is not a newer run."""
    now = int(time.time())
    _write_witness({"id": "toolu_01", "session": SESSION, "at": now - S.WITNESS_TTL_SECONDS - 5},
                   {"id": "toolu_01", "session": SESSION, "at": now})
    assert S.witnessed_runs() == []
    assert _reinforce(mcp)["evidence"] == "self_report"


@pytest.mark.parametrize("tail", ['{"id": "cut', "garbage",
                                  '{"id": "toolu_00", "session": null, "at": 1}'], ids=repr)
def test_a_run_is_readable_after_a_write_that_was_cut_short(memhome, tail):
    S.witness_path().write_text(tail)                  # no newline at the end
    os.chmod(S.witness_path(), 0o600)
    S.record_test_run(run_id="toolu_01", session_id=SESSION)
    assert S.witness_path().read_text().startswith(tail)       # appended, not rewritten
    assert [r.id for r in S.witnessed_runs()] == ["toolu_01"]


@pytest.mark.skipif(os.name == "nt", reason="flock")
def test_a_held_lock_costs_the_run_not_the_session(mcp, monkeypatch):
    import fcntl
    monkeypatch.setattr(S, "WITNESS_LOCK_WAIT_SECONDS", 0.2)
    with open(S.witness_path().with_name(S.witness_path().name + ".lock"), "a+b") as holder:
        fcntl.flock(holder, fcntl.LOCK_EX)
        started = time.monotonic()
        with pytest.raises(OSError):
            S.record_test_run(run_id="toolu_01", session_id=SESSION)
        _run()                                         # the hook: exit 0, no output
        assert time.monotonic() - started < 5
    assert S.witnessed_runs() == []
    _run()
    assert _reinforce(mcp)["evidence"] == "test_passed"


def _within(seconds: float, fn, *args):
    """fn(*args), or a failure when it is still running after ``seconds``."""
    box: list = []
    t = threading.Thread(target=lambda: box.append(fn(*args)), daemon=True)
    t.start()
    t.join(seconds)
    assert not t.is_alive(), "still waiting"
    return box[0]


@pytest.mark.skipif(os.name == "nt", reason="symlinks need a privilege there")
def test_a_link_in_the_witness_place_is_not_written_through(mcp, tmp_path):
    target = tmp_path / "someone-elses.txt"
    target.write_text("theirs\n")
    os.chmod(target, 0o600)
    os.utime(target)
    S.witness_path().symlink_to(target)
    assert S.witnessed_runs() == []
    _run()
    assert target.read_text() == "theirs\n" and not S.witness_path().is_symlink()
    assert _reinforce(mcp)["evidence"] == "test_passed"


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no FIFOs here")
def test_a_fifo_in_the_witness_place_holds_nobody(mcp):
    os.mkfifo(S.witness_path())
    assert _within(10, S.witnessed_runs) == []         # what mem_reinforce reads
    assert _reinforce(mcp)["evidence"] == "self_report"
    assert _within(10, S.record_test_run) and S.witness_path().is_file()
    assert _reinforce(mcp)["evidence"] == "test_passed"


def test_a_witness_the_hook_cannot_write_fails_quietly(mcp):
    S.witness_path().mkdir()
    _run()                                             # exit 0, no output
    assert _reinforce(mcp)["evidence"] == "self_report"


def test_a_deeply_nested_line_is_skipped(mcp):
    S.witness_path().write_text("[" * 100_000 + "\n" + json.dumps(
        {"id": "toolu_ok", "session": SESSION, "at": int(time.time())}) + "\n")
    assert _reinforce(mcp)["evidence_id"] == "toolu_ok"


def test_only_the_end_of_an_overgrown_file_is_read(mcp):
    now = int(time.time())
    first = json.dumps({"id": "toolu_first", "session": SESSION, "at": now}) + "\n"
    junk = json.dumps({"id": "x" * 100, "session": SESSION, "at": 1}) + "\n"
    S.witness_path().write_text(first + junk * 9000 + json.dumps(
        {"id": "toolu_last", "session": SESSION, "at": now}) + "\n")
    assert S.witness_path().stat().st_size > S._WITNESS_READ_MAX
    assert [r.id for r in S.witnessed_runs()] == ["toolu_last"]
    assert _reinforce(mcp)["evidence_id"] == "toolu_last"


def test_expired_runs_are_dropped_from_the_file(memhome):
    then = time.time() - S.WITNESS_TTL_SECONDS - 60
    _write_witness({"id": "toolu_old", "session": SESSION, "at": int(then)})
    os.utime(S.witness_path(), (then, then))
    S.record_test_run(run_id="toolu_new", session_id=SESSION)
    assert "toolu_old" not in S.witness_path().read_text()
    assert [r.id for r in S.witnessed_runs()] == ["toolu_new"]


def test_an_overlong_id_is_still_one_run(mcp):
    _run(run="t" * 5000)
    _run(run="t" * 5000)
    assert len(S.witness_path().read_text()) < 1000
    assert _reinforce(mcp)["evidence"] == "test_passed"
    assert _reinforce(mcp)["evidence"] == "self_report"


def test_an_overlong_session_id_still_binds(mcp, monkeypatch):
    _run(session="s" * 5000)
    assert _reinforce(mcp)["evidence"] == "self_report"
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s" * 5000)
    assert _reinforce(mcp)["evidence"] == "test_passed"


# --- the skill as it was when the run happened ---------------------------------------

def test_a_run_older_than_the_skills_text_does_not_confirm_it(mcp, monkeypatch):
    _run()
    later = int(time.time()) + 5
    monkeypatch.setattr(S, "_now", lambda: later)
    changed = json.loads(mcp.TOOL_HANDLERS["mem_update"](
        {"slug": "skill-x", "body": "restart nginx instead", "reason": "wrong step"})[0].text)
    assert changed.get("ok"), changed
    result = _reinforce(mcp)
    assert result["evidence"] == "self_report" and result["strength"] == 1.0
    assert "older than" in result["warning"]
    # the run is not spent on the refusal: the skill it did follow still gets it
    assert _reinforce(mcp, "skill-y")["evidence"] == "test_passed"


def test_the_spent_run_is_recorded_with_the_version_it_confirmed(mcp):
    _run(run="toolu_01")
    _reinforce(mcp)
    conn = S.connect()
    try:
        used = dict(conn.execute("SELECT * FROM evidence_used").fetchone())
        item = conn.execute("SELECT content_hash FROM memory_items WHERE slug = 'skill-x'").fetchone()
    finally:
        conn.close()
    assert used["evidence"] == "test_passed" and used["evidence_id"] == "toolu_01"
    assert used["slug"] == "skill-x" and used["session_id"] == SESSION
    assert used["content_hash"] == item["content_hash"] and used["used_at"] > 0


# --- one transaction -----------------------------------------------------------------

def test_parallel_calls_spend_one_run_once(conn):
    S.upsert(conn, S.MemoryItem(slug="sk", kind="skill", title="t", body="b"), surface="cli")
    run = S.WitnessedRun("toolu_01", SESSION, int(time.time()))
    barrier, results, errors = threading.Barrier(8), [], []

    def call() -> None:
        own = S.connect(S.default_db_path())
        try:
            barrier.wait(timeout=10)
            results.append(S.reinforce(own, "sk", evidence="test_passed", surface="mcp",
                                       runs=[run]))
        except Exception as exc:          # pragma: no cover - reported below
            errors.append(exc)
        finally:
            own.close()

    threads = [threading.Thread(target=call) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert not errors and len(results) == 8
    assert sorted(r["evidence"] for r in results).count("test_passed") == 1
    row = conn.execute("SELECT strength, confirmed_count, access_count FROM memory_items "
                       "WHERE slug = 'sk'").fetchone()
    assert row["confirmed_count"] == 1 and row["access_count"] == 8
    assert row["strength"] == pytest.approx(1.0 + S.STRENGTH_BOOST)
    assert conn.execute("SELECT COUNT(*) FROM evidence_used").fetchone()[0] == 1


def test_a_failed_strength_write_does_not_spend_the_run(conn):
    S.upsert(conn, S.MemoryItem(slug="sk", kind="skill", title="t", body="b"), surface="cli")
    run = S.WitnessedRun("toolu_01", None, int(time.time()))
    conn.execute("CREATE TRIGGER boom BEFORE UPDATE OF strength ON memory_items "
                 "BEGIN SELECT RAISE(ABORT, 'boom'); END")
    with pytest.raises(Exception, match="boom"):
        S.reinforce(conn, "sk", evidence="test_passed", surface="mcp", runs=[run])
    assert conn.execute("SELECT COUNT(*) FROM evidence_used").fetchone()[0] == 0
    conn.execute("DROP TRIGGER boom")
    assert S.reinforce(conn, "sk", evidence="test_passed", surface="mcp",
                       runs=[run])["confirmed_count"] == 1


def test_a_spent_id_cannot_be_recorded_twice(conn):
    S.upsert(conn, S.MemoryItem(slug="sk", kind="skill", title="t", body="b"), surface="cli")
    run = S.WitnessedRun("toolu_01", None, int(time.time()))
    S.reinforce(conn, "sk", evidence="test_passed", runs=[run])
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO evidence_used (evidence, evidence_id, slug, used_at) "
                     "VALUES ('test_passed', 'toolu_01', 'sk', 1)")


def test_a_run_that_left_the_window_before_the_write_does_not_count(conn):
    S.upsert(conn, S.MemoryItem(slug="sk", kind="skill", title="t", body="b"), surface="cli")
    conn.execute("UPDATE memory_items SET updated_at = 0")
    for at in (int(time.time()) - S.WITNESS_TTL_SECONDS - 5, int(time.time()) + 3600):
        result = S.reinforce(conn, "sk", evidence="test_passed", surface="mcp",
                             runs=[S.WitnessedRun("toolu_01", None, at)])
        assert result["evidence"] == "self_report" and result["unbacked"] == "no-run"
    assert conn.execute("SELECT COUNT(*) FROM evidence_used").fetchone()[0] == 0


def test_the_wait_for_the_write_lock_counts_against_the_window(conn):
    S.upsert(conn, S.MemoryItem(slug="sk", kind="skill", title="t", body="b"), surface="cli")
    conn.execute("UPDATE memory_items SET updated_at = 0")
    run = S.WitnessedRun("toolu_01", None, int(time.time()) - S.WITNESS_TTL_SECONDS + 1)
    held = threading.Event()

    def hold() -> None:
        other = S.connect(S.default_db_path())
        other.execute("BEGIN IMMEDIATE")
        held.set()
        time.sleep(2.5)
        other.execute("ROLLBACK")
        other.close()

    holder = threading.Thread(target=hold)
    holder.start()
    assert held.wait(10)
    try:
        result = S.reinforce(conn, "sk", evidence="test_passed", surface="mcp", runs=[run])
    finally:
        holder.join()
    assert result["evidence"] == "self_report" and result["unbacked"] == "no-run"


@pytest.mark.parametrize("evidence", ["diff_accepted", "user_confirmed"])
def test_a_test_run_backs_test_passed_only(conn, evidence):
    S.upsert(conn, S.MemoryItem(slug="sk", kind="skill", title="t", body="b"), surface="cli")
    run = S.WitnessedRun("toolu_01", None, int(time.time()))
    result = S.reinforce(conn, "sk", evidence=evidence, runs=[run])
    assert result["evidence"] == "self_report" and result["strength"] == 1.0
    assert S.reinforce(conn, "sk", evidence="test_passed", runs=[run])["confirmed_count"] == 1
    assert S.reinforce(conn, "sk", evidence=evidence)["confirmed_count"] == 2     # unchecked caller


def test_the_reason_does_not_depend_on_the_order_of_runs(conn):
    S.upsert(conn, S.MemoryItem(slug="a", kind="skill", title="t", body="b"), surface="cli")
    S.upsert(conn, S.MemoryItem(slug="sk", kind="skill", title="t2", body="b2"), surface="cli")
    now = int(time.time())
    conn.execute("UPDATE memory_items SET updated_at = ?", (now - 10,))
    used, early = S.WitnessedRun("toolu_used", None, now), S.WitnessedRun("toolu_early", None, now - 60)
    assert S.reinforce(conn, "a", evidence="test_passed", runs=[used])["evidence_id"] == "toolu_used"
    for runs in ([used, early], [early, used]):
        assert S.reinforce(conn, "sk", evidence="test_passed",
                           runs=runs)["unbacked"] == "older-than-skill"
    assert S.reinforce(conn, "sk", evidence="test_passed", runs=[used])["unbacked"] == "spent"


def test_a_run_in_the_second_of_the_change_still_counts(conn):
    """updated_at is kept to the second, and so is the run: equal is not older."""
    S.upsert(conn, S.MemoryItem(slug="sk", kind="skill", title="t", body="b"), surface="cli")
    at = conn.execute("SELECT updated_at FROM memory_items").fetchone()[0]
    assert S.reinforce(conn, "sk", evidence="test_passed",
                       runs=[S.WitnessedRun("toolu_01", None, at)])["confirmed_count"] == 1


def test_a_change_of_metadata_is_a_change(mcp, monkeypatch):
    _run()
    later = int(time.time()) + 5
    monkeypatch.setattr(S, "_now", lambda: later)
    conn = S.connect()
    item = S.get(conn, "skill-x")
    item.tags = ["nginx"]
    S.upsert(conn, item, surface="mcp", explicit={"tags"})
    assert S.get(conn, "skill-x").updated_at == later
    conn.close()
    result = _reinforce(mcp)
    assert result["evidence"] == "self_report" and "metadata" in result["warning"]


def test_no_runs_given_means_no_confirmation(conn):
    S.upsert(conn, S.MemoryItem(slug="sk", kind="skill", title="t", body="b"), surface="cli")
    result = S.reinforce(conn, "sk", evidence="test_passed", surface="mcp", runs=[])
    assert result["evidence"] == "self_report" and result["strength"] == 1.0


def test_a_run_is_not_spent_on_a_record_that_is_not_a_skill(conn):
    S.upsert(conn, S.MemoryItem(slug="n", kind="note", title="t", body="b"), surface="cli")
    S.upsert(conn, S.MemoryItem(slug="sk", kind="skill", title="t", body="b"), surface="cli")
    run = S.WitnessedRun("toolu_01", None, int(time.time()))
    assert S.reinforce(conn, "n", evidence="test_passed", runs=[run]) is None
    assert S.reinforce(conn, "sk", evidence="test_passed", runs=[run])["confirmed_count"] == 1


def test_a_failure_spends_no_run(conn):
    S.upsert(conn, S.MemoryItem(slug="sk", kind="skill", title="t", body="b"), surface="cli")
    run = S.WitnessedRun("toolu_01", None, int(time.time()))
    assert S.reinforce(conn, "sk", evidence="failure", runs=[run])["failure_count"] == 1
    assert S.reinforce(conn, "sk", evidence="test_passed", runs=[run])["confirmed_count"] == 1


def test_an_older_database_gets_the_table_on_open(memhome):
    conn = S.connect(memhome / "memory.db")
    S.init_schema(conn)
    conn.execute("DROP TABLE evidence_used")
    conn.close()
    conn = S.connect(memhome / "memory.db")
    S.init_schema(conn)
    S.upsert(conn, S.MemoryItem(slug="sk", kind="skill", title="t", body="b"), surface="cli")
    run = S.WitnessedRun("toolu_01", None, int(time.time()))
    assert S.reinforce(conn, "sk", evidence="test_passed", runs=[run])["confirmed_count"] == 1
    conn.close()


# --- the agent's word ----------------------------------------------------------------------

@pytest.mark.parametrize("evidence", ["diff_accepted", "user_confirmed"])
def test_an_unbacked_claim_over_mcp_is_a_self_report(mcp, evidence):
    result = _reinforce(mcp, evidence=evidence)
    assert result["evidence"] == "self_report" and result["strength"] == 1.0
    assert result["confirmed_count"] == 0 and result["access_count"] == 1
    assert evidence in result["warning"]
    assert "skillmem reinforce" not in result["warning"]       # no recipe for the agent
    assert _row() == {"strength": 1.0, "confirmed_count": 0, "access_count": 1}


@pytest.mark.parametrize("evidence", ["diff_accepted", "user_confirmed"])
def test_a_test_run_does_not_back_another_kind_of_claim(mcp, evidence):
    _run()
    assert _reinforce(mcp, evidence=evidence)["evidence"] == "self_report"
    assert _reinforce(mcp)["evidence"] == "test_passed"        # and it was not spent


def test_failure_and_self_report_over_mcp_are_as_before(mcp):
    assert _reinforce(mcp, evidence="self_report")["strength"] == 1.0
    failed = _reinforce(mcp, evidence="failure")
    assert failed["strength"] < 1.0 and failed["failure_count"] == 1 and "warning" not in failed


@pytest.mark.parametrize("evidence", ["test_passed", "diff_accepted", "user_confirmed"])
def test_the_cli_is_not_gated(memhome, evidence):
    conn = S.connect()
    S.init_schema(conn)
    S.upsert(conn, S.MemoryItem(slug="sk", kind="skill", title="t", body="b"), surface="cli")
    conn.close()
    for n in (1, 2):
        result = CliRunner().invoke(cli.main, ["reinforce", "sk", "--evidence", evidence])
        assert result.exit_code == 0 and f"evidence={evidence}" in result.output
        assert _row("sk")["confirmed_count"] == n


def test_the_tool_says_what_counts(mcp):
    tool = next(t for t in mcp.TOOLS if t.name == "mem_reinforce")
    text = " ".join(tool.description.split())
    assert "once" in text and "session" in text and "double-counts" not in text
    assert "diff_accepted" in text and "self_report" in text
    described = " ".join(tool.inputSchema["properties"]["evidence"]["description"].split())
    assert "diff_accepted / user_confirmed: outside signal, raises" not in described


def test_purging_the_database_takes_the_witness_with_it(memhome, monkeypatch):
    from pathlib import Path
    monkeypatch.setattr(Path, "home", staticmethod(lambda: memhome))
    monkeypatch.setattr(S, "owner_present", lambda: True)      # purging is the owner's
    db = memhome / "other.db"
    conn = S.connect(db)
    S.init_schema(conn)
    conn.close()
    S.record_test_run(db, run_id="toolu_01", session_id=SESSION)
    S.record_test_run(run_id="toolu_02", session_id=SESSION)   # the default database's
    result = CliRunner().invoke(cli.main, ["--db", str(db), "uninstall", "--no-codex",
                                           "--no-editors", "--purge-db"])
    assert result.exit_code == 0, result.output
    assert [p.name for p in memhome.iterdir() if p.name.startswith("other.db")] == []
    assert S.witness_path(memhome / "memory.db").exists()


# --- an option in quotes is still the option ------------------------------------

@pytest.mark.parametrize("command", [
    'pytest "--collect-only" -q', "pytest '--co'", 'cargo test "--no-run"',
    "pytest --collect-only=yes", 'pytest "--help"', 'go test "-list" .', 'pytest "--co',
])
def test_a_quoted_option_that_runs_no_tests_is_no_run(mcp, command):
    _run(command=command)
    assert not S.witnessed_pass()
    assert _reinforce(mcp)["evidence"] == "self_report"


@pytest.mark.parametrize("command", [
    'pytest -k "nginx" -q', "pytest tests/test_x.py --maxfail=1", 'pytest -k "not --help"',
    "pytest -k 'reload and not --co'",
])
def test_quotes_and_values_elsewhere_do_not_cost_the_run(mcp, command):
    _run(command=command)
    assert _reinforce(mcp)["evidence"] == "test_passed"
