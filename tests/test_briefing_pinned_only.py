"""The session briefing gives the text of pinned rules only.

Two series of 24 tasks: a briefing of every recent rule's text delivered the
rule a task needed and, beside it, rules the task did not ask for, which the
agent then applied out of place. A rule that must hold in every task is the
one the owner pinned; the rest are found by search, and the briefing says how
many there are.
"""

from __future__ import annotations

import json

from click.testing import CliRunner

from skillmem import storage as S
from skillmem.cli import main as cli_main
from tests import owner_trusts

T0 = 1_780_000_000


def _rule(conn, slug, *, body="do it this way", pinned=False, trusted=True, updated=T0,
          kind="feedback"):
    S.upsert(conn, S.MemoryItem(slug=slug, kind=kind, title=f"Title of {slug}", body=body,
                                origin="owner"))
    if trusted:
        owner_trusts(conn, slug, trusted=True)
    conn.execute("UPDATE memory_items SET updated_at = ?, pinned = ? WHERE slug = ?",
                 (updated, int(pinned), slug))
    conn.commit()


def _items(brief, kind="feedback"):
    return [it for sec in brief["sections"] if sec["kind"] == kind for it in sec["items"]]


def _inject(*args):
    result = CliRunner().invoke(cli_main, ["inject", *args], catch_exceptions=False)
    assert result.exit_code == 0
    return result.output


def test_only_a_pinned_rule_is_given_and_with_its_text(conn):
    _rule(conn, "always", body="never send without a yes", pinned=True)
    _rule(conn, "sometimes", body="three lines in thousands")
    brief = S.briefing(conn)
    (item,) = _items(brief)
    assert item["slug"] == "always" and item["body"] == "never send without a yes"


def test_an_unpinned_rule_gives_neither_text_nor_title_and_is_counted(conn):
    _rule(conn, "always", pinned=True)
    for i in range(3):
        _rule(conn, f"sometimes-{i}", body=f"UNPINNED-TEXT-{i}")
    brief = S.briefing(conn)
    assert brief["rules_by_search"] == 3
    assert brief["omitted"] == 0          # not shown by design is not "did not fit"
    out = _inject()
    assert "UNPINNED-TEXT" not in out and "sometimes-" not in out
    line = [ln for ln in out.splitlines() if "3 more approved rules" in ln]
    assert len(line) == 1 and "mem_search" in line[0] and "skillmem search" in line[0]


def test_no_pinned_rule_leaves_the_count_line_alone(conn, memhome):
    _rule(conn, "sometimes", body="UNPINNED-TEXT")
    brief = S.briefing(conn)
    assert _items(brief) == [] and brief["rules_by_search"] == 1
    out = _inject()
    assert "## FEEDBACK" not in out and "1 more approved rule " in out


def test_no_count_line_when_every_rule_is_pinned(conn, memhome):
    _rule(conn, "always", pinned=True)
    assert S.briefing(conn)["rules_by_search"] == 0
    assert "more approved rule" not in _inject()


def test_a_pinned_unapproved_rule_is_not_given(conn):
    _rule(conn, "agent-wrote", body="AGENT-TEXT", pinned=True, trusted=False)
    brief = S.briefing(conn)
    assert _items(brief) == [] and brief["unapproved"] == 1 and brief["rules_by_search"] == 0


def test_pinned_rules_that_do_not_fit_are_named(conn, memhome):
    _rule(conn, "fits", body="a" * 300, pinned=True, updated=T0 + 3)
    _rule(conn, "title-only", body="b" * 700, pinned=True, updated=T0 + 2)
    _rule(conn, "no-room", body="c" * 700, pinned=True, updated=T0 + 1)
    brief = S.briefing(conn, budget_tokens=100)              # 400 characters
    assert [it["slug"] for it in _items(brief)] == ["fits", "title-only"]
    assert brief["pinned_cut"] == ["title-only", "no-room"]
    out = _inject("--budget", "100")
    line = [ln for ln in out.splitlines() if "PINNED" in ln]
    assert len(line) == 1
    assert "title-only, no-room" in line[0] and "do not fit" in line[0]
    assert "mem_get" in line[0] and "skillmem cat" in line[0]


def test_nothing_is_said_of_fit_when_every_pinned_rule_fits(conn, memhome):
    _rule(conn, "always", pinned=True)
    assert S.briefing(conn)["pinned_cut"] == []
    assert "PINNED" not in _inject()


def test_a_long_list_of_cut_pinned_rules_is_named_in_part_and_counted(conn, memhome):
    for i in range(60):
        _rule(conn, f"pinned-rule-number-{i:02d}", body="x" * 500, pinned=True, updated=T0 + i)
    brief = S.briefing(conn, budget_tokens=50)
    assert len(brief["pinned_cut"]) == 60
    out = _inject("--budget", "50")
    line = next(ln for ln in out.splitlines() if "PINNED" in ln)
    assert "more" in line and len(line) < 1200
    assert len(out) < 10_000


def test_a_row_cap_on_pinned_rules_names_what_it_cut(conn):
    for i in range(3):
        _rule(conn, f"p{i}", pinned=True, updated=T0 + i)
    brief = S.briefing(conn, per_kind_limit=2)
    assert [it["slug"] for it in _items(brief)] == ["p2", "p1"]
    assert brief["pinned_cut"] == ["p0"]


def test_user_records_are_listed_as_before(conn):
    _rule(conn, "owner-profile", kind="user", body="prefers short answers")
    (item,) = _items(S.briefing(conn), kind="user")
    assert item["slug"] == "owner-profile" and "body" not in item
    assert S.briefing(conn)["rules_by_search"] == 0


def test_the_flag_brings_back_every_recent_rule_with_its_text(conn, memhome, monkeypatch):
    _rule(conn, "always", pinned=True)
    _rule(conn, "sometimes", body="UNPINNED-TEXT")
    assert len(_items(S.briefing(conn, rules="all"))) == 2
    assert "UNPINNED-TEXT" in _inject("--rules", "all")
    monkeypatch.setenv("SKILLMEM_BRIEFING_RULES", "all")
    assert "UNPINNED-TEXT" in _inject()
    assert "UNPINNED-TEXT" not in _inject("--rules", "pinned")     # the option wins
    monkeypatch.setenv("SKILLMEM_BRIEFING_RULES", "nonsense")
    assert "UNPINNED-TEXT" not in _inject()                        # the default


def test_the_json_carries_the_new_fields(conn, memhome):
    _rule(conn, "always", pinned=True)
    _rule(conn, "sometimes")
    parsed = json.loads(_inject("--format", "json"))
    assert parsed["rules"] == "pinned"
    assert parsed["rules_by_search"] == 1 and parsed["pinned_cut"] == []


def test_doctor_says_which_pinned_rules_the_briefing_cannot_hold(conn, memhome):
    _rule(conn, "fits", body="a" * 300, pinned=True, updated=T0 + 2)
    _rule(conn, "too-long", body="b" * 9000, pinned=True, updated=T0 + 1)
    _rule(conn, "sometimes")
    result = CliRunner().invoke(cli_main, ["doctor"], catch_exceptions=False)
    info = json.loads(result.output)["briefing"]
    assert info["pinned_rules"] == 2 and info["pinned_in_full"] == 1
    assert info["pinned_not_in_full"] == ["too-long"]
    assert info["rules_by_search"] == 1
    assert "too-long" in info["warning"]


def test_doctor_has_no_warning_when_the_pinned_rules_fit(conn, memhome):
    _rule(conn, "fits", pinned=True)
    info = json.loads(CliRunner().invoke(cli_main, ["doctor"],
                                         catch_exceptions=False).output)["briefing"]
    assert info["pinned_not_in_full"] == [] and "warning" not in info
