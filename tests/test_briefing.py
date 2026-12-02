"""Briefing / `skillmem inject` — the SessionStart hook payload."""

from __future__ import annotations

import json

from click.testing import CliRunner

from skillmem import storage as S
from skillmem.cli import main as cli_main
from tests import owner_trusts


def _seed(conn) -> None:
    """The briefing shows only what the owner approved (v10), so the fixtures are
    approved the way a person at a terminal would approve their own writes."""
    for slug, kind, title, body in (
        ("user-sergey", "user", "Owner profile", "prefers short answers"),
        ("feedback-no-guessing", "feedback", "Verify before claiming", "search first"),
        ("ref-something", "reference", "Some reference", "not injected by default"),
    ):
        S.upsert(conn, S.MemoryItem(slug=slug, kind=kind, title=title, body=body,
                                    origin="owner"))
        owner_trusts(conn, slug, trusted=True)
    # a rule's text is briefed only when the rule is pinned
    conn.execute("UPDATE memory_items SET pinned = 1 WHERE kind = 'feedback'")
    conn.commit()


def test_briefing_empty_db(conn):
    brief = S.briefing(conn)
    assert brief["sections"] == []
    assert brief["omitted"] == 0
    assert brief["approx_tokens"] == 0


def test_briefing_has_user_then_feedback_sections(conn):
    _seed(conn)
    brief = S.briefing(conn)  # default kinds: user, feedback
    kinds = [s["kind"] for s in brief["sections"]]
    assert kinds == ["user", "feedback"]  # user always first
    assert brief["sections"][0]["items"][0]["slug"] == "user-sergey"
    # reference is not part of the default briefing
    assert "reference" not in kinds


def test_briefing_respects_token_budget(conn):
    _seed(conn)
    brief = S.briefing(conn, budget_tokens=1)
    assert brief["sections"] == []
    assert brief["omitted"] == 1  # the user row; the pinned rule is named, not counted
    assert brief["pinned_cut"] == ["feedback-no-guessing"]
    assert brief["approx_tokens"] == 0


def test_inject_cli_on_empty_db(memhome):
    result = CliRunner().invoke(cli_main, ["inject"], catch_exceptions=False)
    assert result.exit_code == 0
    assert "# skillmem briefing" in result.output


def test_inject_cli_renders_sections(conn, memhome):
    _seed(conn)
    result = CliRunner().invoke(cli_main, ["inject"], catch_exceptions=False)
    assert result.exit_code == 0
    assert "## USER" in result.output
    assert "## FEEDBACK" in result.output
    assert "[user-sergey] Owner profile" in result.output

    result = CliRunner().invoke(
        cli_main, ["inject", "--format", "json"], catch_exceptions=False
    )
    assert result.exit_code == 0
    parsed = json.loads(result.output)
    assert [s["kind"] for s in parsed["sections"]] == ["user", "feedback"]
