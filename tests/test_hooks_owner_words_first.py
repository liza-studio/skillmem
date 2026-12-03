"""What a hook hands over says, in one line, that the owner's current message
outranks a memory record.

A record is what was true when it was written; the message is what the owner
wants now. Nothing the hooks printed said which wins when the two differ.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from skillmem import hooks as H, storage as S
from skillmem.cli import main as cli_main
from tests import owner_trusts


@pytest.fixture
def db(memhome: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.setenv("SKILLMEM_HOOK_LOG", str(tmp_path / "hooks.log"))
    monkeypatch.setenv("SKILLMEM_AUTO_RECALL_MIN_COSINE", "0")
    path = memhome / "memory.db"
    conn = S.connect(path)
    S.init_schema(conn)
    S.upsert(conn, S.MemoryItem(slug="stavka-chasa", kind="feedback", origin="owner",
                                title="Ставка подрядчика: 1200 за час",
                                body="Часы подрядчика считать по ставке 1200 рублей."))
    owner_trusts(conn, "stavka-chasa", trusted=True)
    conn.execute("UPDATE memory_items SET pinned = 1")
    conn.commit()
    conn.close()
    return path


def _context(db: Path, name: str, payload: dict) -> str:
    result = CliRunner().invoke(cli_main, ["--db", str(db), "hook", name],
                                input=json.dumps(payload, ensure_ascii=False),
                                catch_exceptions=False)
    assert result.exit_code == 0, result.output
    return json.loads(result.output)["hookSpecificOutput"]["additionalContext"]


def test_the_line_is_one_line_and_says_which_wins():
    assert "\n" not in H.OWNER_WORDS_FIRST
    assert "current message" in H.OWNER_WORDS_FIRST and "memory" in H.OWNER_WORDS_FIRST


def test_auto_recall_says_it_before_the_records(db):
    context = _context(db, "auto-recall", {
        "prompt": "посчитай часы подрядчика по ставке 1500", "session_id": "s1"})
    assert context.count(H.OWNER_WORDS_FIRST) == 1
    assert context.index(H.OWNER_WORDS_FIRST) < context.index("[stavka-chasa]")


def test_tool_recall_says_it_before_the_records(db):
    context = _context(db, "tool-recall", {
        "tool_name": "Bash", "session_id": "s2",
        "tool_input": {"command": "ставка подрядчика часы"}})
    assert context.count(H.OWNER_WORDS_FIRST) == 1
    assert context.index(H.OWNER_WORDS_FIRST) < context.index("[stavka-chasa]")


def test_the_briefing_says_it_before_the_rules(db):
    out = CliRunner().invoke(cli_main, ["--db", str(db), "inject"], catch_exceptions=False).output
    assert out.count(H.OWNER_WORDS_FIRST) == 1
    assert out.index(H.OWNER_WORDS_FIRST) < out.index("[stavka-chasa]")


def test_a_briefing_with_no_record_does_not_say_it(memhome):
    out = CliRunner().invoke(cli_main, ["inject"], catch_exceptions=False).output
    assert H.OWNER_WORDS_FIRST not in out


def test_a_hook_with_nothing_to_show_stays_silent(db):
    result = CliRunner().invoke(
        cli_main, ["--db", str(db), "hook", "auto-recall"],
        input=json.dumps({"prompt": "zzzz qqqq xxxx wwww", "session_id": "s3"}),
        catch_exceptions=False)
    assert result.output.strip() == ""
