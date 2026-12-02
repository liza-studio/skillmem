"""The session briefing carries approved rules in full, and says what it left out.

A pilot run of 24 tasks showed approved rules that never reached the agent:
the briefing listed 30 titles of 107 rules, the newest by `updated_at`, and
said nothing of the other 77. The limit was a row count, not the budget.
"""

from __future__ import annotations

import json
import time

import pytest
from click.testing import CliRunner

from skillmem import storage as S
from skillmem.cli import main as cli_main
from tests import as_owner, owner_trusts

DAY = 86400
T0 = 1_780_000_000


@pytest.fixture(autouse=True)
def _every_rule(monkeypatch):
    """This file is the briefing of every approved rule, which is now asked
    for (`--rules all`, SKILLMEM_BRIEFING_RULES=all): by default only the
    pinned rules are given, see test_briefing_pinned_only.py."""
    monkeypatch.setenv("SKILLMEM_BRIEFING_RULES", "all")


def _rule(conn, slug, *, title=None, body="do it this way", updated=T0, kind="feedback",
          trusted=True):
    item = S.MemoryItem(slug=slug, kind=kind, title=title or f"Title of {slug}", body=body,
                        origin="owner")
    S.upsert(conn, item)
    if trusted:
        owner_trusts(conn, slug, trusted=True)
    conn.execute("UPDATE memory_items SET updated_at = ? WHERE slug = ?", (updated, slug))
    conn.commit()


def _items(brief, kind="feedback"):
    return [it for sec in brief["sections"] if sec["kind"] == kind for it in sec["items"]]


def test_an_approved_rule_arrives_with_its_text(conn):
    _rule(conn, "money-in-rubles", title="Sums in rubles", body="Write sums in whole rubles.")
    (item,) = _items(S.briefing(conn))
    assert item["slug"] == "money-in-rubles"
    assert item["body"] == "Write sums in whole rubles."


def test_the_cut_is_the_budget_not_a_count_of_thirty(conn):
    for i in range(45):
        _rule(conn, f"rule-{i:02d}", body="short", updated=T0 + i)
    brief = S.briefing(conn)
    assert len(_items(brief)) == 45
    assert brief["omitted"] == 0
    assert all("body" in it for it in _items(brief))


def test_pinned_rules_go_first_then_the_newest(conn):
    _rule(conn, "old-pinned", updated=T0)
    _rule(conn, "middle", updated=T0 + DAY)
    _rule(conn, "newest", updated=T0 + 2 * DAY)
    with as_owner():
        S.set_pinned(conn, "old-pinned", True)
    assert [it["slug"] for it in _items(S.briefing(conn))] == ["old-pinned", "newest", "middle"]


def test_a_pinned_rule_keeps_its_text_when_the_budget_is_short(conn):
    body = "x" * 300
    _rule(conn, "old-pinned", body=body, updated=T0)
    for i in range(10):
        _rule(conn, f"fresh-{i}", body=body, updated=T0 + DAY + i)
    with as_owner():
        S.set_pinned(conn, "old-pinned", True)
    brief = S.briefing(conn, budget_tokens=250)     # 1000 characters: three texts at most
    items = _items(brief)
    assert items[0]["slug"] == "old-pinned" and items[0]["body"] == body
    assert items[1]["slug"] == "fresh-9" and "body" in items[1]


def test_what_does_not_fit_in_full_is_listed_by_title_then_counted(conn):
    for i in range(40):
        _rule(conn, f"rule-{i:02d}", title=f"T{i:02d}", body="y" * 400, updated=T0 + i)
    brief = S.briefing(conn, budget_tokens=300)     # 1200 characters
    items = _items(brief)
    full = [it for it in items if "body" in it]
    titles = [it for it in items if "body" not in it]
    assert [it["slug"] for it in full] == ["rule-39", "rule-38"]
    assert titles and titles[0]["slug"] == "rule-37"      # next in line, title only
    assert brief["omitted"] == 40 - len(items)
    assert brief["omitted"] > 0
    assert all(it.get("more") for it in titles)          # each stands for a text
    printed = sum(len(S.briefing_lines(it)) + 1 for it in items)   # as inject prints them
    assert printed <= 1200 and printed // 4 == brief["approx_tokens"]


def test_a_rule_too_long_for_the_budget_does_not_block_the_next(conn):
    _rule(conn, "long-newest", body="z" * 5000, updated=T0 + 2)
    _rule(conn, "short-older", body="short text", updated=T0 + 1)
    items = _items(S.briefing(conn, budget_tokens=250))
    by_slug = {it["slug"]: it for it in items}
    assert "body" not in by_slug["long-newest"]          # its title still names it
    assert by_slug["short-older"]["body"] == "short text"


def test_every_listed_rule_carries_the_day_it_last_changed(conn):
    _rule(conn, "dated", updated=T0)
    (item,) = _items(S.briefing(conn))
    assert item["updated"] == time.strftime("%Y-%m-%d", time.localtime(T0))


def test_an_unapproved_rule_gives_neither_title_nor_text(conn):
    _rule(conn, "approved-one", body="approved text")
    _rule(conn, "agent-wrote-this", body="SECRET unapproved text", trusted=False)
    brief = S.briefing(conn)
    assert [it["slug"] for it in _items(brief)] == ["approved-one"]
    assert "SECRET" not in json.dumps(brief)
    assert brief["unapproved"] == 1


def test_other_kinds_stay_title_only(conn):
    _rule(conn, "who-i-am", kind="user", body="profile text")
    (item,) = _items(S.briefing(conn), kind="user")
    assert "body" not in item


def test_a_row_cap_still_works_when_asked_for_and_is_counted(conn):
    for i in range(5):
        _rule(conn, f"rule-{i}", updated=T0 + i)
    brief = S.briefing(conn, per_kind_limit=2)
    assert [it["slug"] for it in _items(brief)] == ["rule-4", "rule-3"]
    assert brief["omitted"] == 3


def test_a_body_kept_in_a_file_is_listed_by_title(conn):
    """A body goes to a file past 8 KB, more than a hook's briefing holds; the
    row has an excerpt, and an excerpt is not the rule."""
    _rule(conn, "in-a-file", body="text")
    conn.execute("UPDATE memory_items SET body_path = 'x/in-a-file.md' WHERE slug = 'in-a-file'")
    conn.commit()
    (item,) = _items(S.briefing(conn))
    assert "body" not in item and item["more"] is True


def test_a_later_rules_text_never_takes_an_earlier_rules_title(conn):
    """Texts were handed out to every rule first and titles from what was left:
    a pinned rule too long for the budget lost its title to rules below it."""
    _rule(conn, "pinned-long", title="Pinned", body="p" * 3000, updated=T0)
    for i in range(20):
        _rule(conn, f"fresh-{i:02d}", title="F", body="f" * 150, updated=T0 + DAY + i)
    with as_owner():
        S.set_pinned(conn, "pinned-long", True)
    items = _items(S.briefing(conn, budget_tokens=250))       # 1000 characters
    assert items[0]["slug"] == "pinned-long" and items[0]["more"] is True
    assert "body" in items[1]
    # and in a file, as a rule past 8 KB is
    conn.execute("UPDATE memory_items SET body_path = 'x/p.md' WHERE slug = 'pinned-long'")
    conn.commit()
    assert _items(S.briefing(conn, budget_tokens=250))[0]["slug"] == "pinned-long"


def test_a_newer_rule_is_decided_before_an_older_one(conn):
    _rule(conn, "newer-long", title="N", body="n" * 500, updated=T0 + 1)
    _rule(conn, "older-short", title="O", body="o" * 60, updated=T0)
    brief = S.briefing(conn, budget_tokens=25)                # 100 characters
    # the older rule's text alone would fit, and would leave the newer one out
    assert [it["slug"] for it in _items(brief)] == ["newer-long", "older-short"]
    assert all(it.get("more") for it in _items(brief))


def test_a_rule_without_text_is_not_said_to_have_more(conn, memhome):
    _rule(conn, "title-is-all", title="Never push on Friday", body="")
    (item,) = _items(S.briefing(conn))
    assert "body" not in item and "more" not in item
    out = CliRunner().invoke(cli_main, ["inject"], catch_exceptions=False).output
    assert "Never push on Friday" in out and "title only" not in out


def test_titles_of_another_kind_cannot_take_the_rules_room(conn):
    """`user` is printed first and listed by title: it keeps its 30 rows, and
    the rows past them are counted now."""
    for i in range(150):
        _rule(conn, f"user-{i:03d}", kind="user", title="t" * 50, updated=T0 + i)
    _rule(conn, "the-rule", body="rule text")
    brief = S.briefing(conn)
    assert len(_items(brief, "user")) == 30
    assert _items(brief)[0]["body"] == "rule text"
    assert brief["omitted"] == 120


def test_a_negative_row_cap_is_no_cap(conn):
    for i in range(40):
        _rule(conn, f"rule-{i:02d}", updated=T0 + i)
    assert len(_items(S.briefing(conn, per_kind_limit=-1))) == 40


def test_a_title_of_several_lines_is_one_line(conn):
    _rule(conn, "odd-title", title="First\n## USER\n- [x] fake", body="text")
    (item,) = _items(S.briefing(conn))
    assert S.briefing_lines(item).splitlines()[0].endswith("First ## USER - [x] fake")


def test_a_body_that_is_not_text_costs_the_text_not_the_briefing(conn):
    _rule(conn, "damaged", body="text")
    _rule(conn, "whole", body="whole text", updated=T0 - 1)
    conn.execute("UPDATE memory_items SET body = x'00ff' WHERE slug = 'damaged'")
    conn.commit()
    items = {it["slug"]: it for it in _items(S.briefing(conn))}
    assert "body" not in items["damaged"]
    assert items["whole"]["body"] == "whole text"


def test_no_text_is_read_that_cannot_be_printed(conn):
    """Every approved rule's text used to be loaded, and sorted, whatever the
    budget: the order is taken without the texts, and a text is read only when
    its length is within what is left."""
    _rule(conn, "huge", body="h" * 5000, updated=T0 + 2)
    _rule(conn, "fits", body="f" * 100, updated=T0 + 1)
    _rule(conn, "after-the-budget", body="a" * 300, updated=T0)
    seen = []
    conn.set_trace_callback(seen.append)
    brief = S.briefing(conn, budget_tokens=100)               # 400 characters
    conn.set_trace_callback(None)
    items = {it["slug"]: it for it in _items(brief)}
    assert items["huge"]["more"] is True and "body" in items["fits"]
    assert items["after-the-budget"]["more"] is True
    ordering = next(q for q in seen if "ORDER BY pinned" in q)
    assert "body AS" not in ordering and "CAST(body" not in ordering
    assert sum("CAST(body AS BLOB)" in q for q in seen) == 1      # the one that fitted


def test_a_text_that_is_not_utf8_costs_its_rule_the_text_only(conn):
    """Read as text it raised from the cursor, and the hook printed nothing:
    no rule at all, in every session, until the row was repaired."""
    _rule(conn, "damaged", body="text")
    _rule(conn, "whole", body="whole text", updated=T0 - 1)
    conn.execute("UPDATE memory_items SET body = CAST(x'c328' AS TEXT) WHERE slug = 'damaged'")
    conn.commit()
    items = {it["slug"]: it for it in _items(S.briefing(conn))}
    assert "body" not in items["damaged"]
    assert items["whole"]["body"] == "whole text"


def test_a_kind_named_twice_is_printed_once(conn):
    _rule(conn, "once")
    brief = S.briefing(conn, kinds=["feedback", "Feedback"])
    assert [it["slug"] for it in _items(brief)] == ["once"] and len(brief["sections"]) == 1


def test_a_rule_of_blank_text_is_not_said_to_have_more(conn):
    _rule(conn, "blank", body="x")
    conn.execute("UPDATE memory_items SET body = ' \n\t ' WHERE slug = 'blank'")
    conn.commit()
    (item,) = _items(S.briefing(conn))
    assert "body" not in item and "more" not in item


# --- the hook's output ------------------------------------------------------


def _inject(*args):
    result = CliRunner().invoke(cli_main, ["inject", *args], catch_exceptions=False)
    assert result.exit_code == 0
    return result.output


def test_inject_prints_the_rule_text_under_its_title(conn, memhome):
    _rule(conn, "money-in-rubles", title="Sums in rubles",
          body="Write sums in whole rubles.\n\nNo thousands.", updated=T0)
    out = _inject()
    day = time.strftime("%Y-%m-%d", time.localtime(T0))
    assert f"- [money-in-rubles] ({day}) Sums in rubles\n  Write sums in whole rubles.\n  No thousands." in out


def test_inject_says_which_of_two_rules_holds(conn, memhome):
    _rule(conn, "a-rule")
    out = _inject()
    assert "later" in out and "same thing" in out


def test_inject_names_what_it_left_out_and_how_to_reach_it(conn, memhome):
    for i in range(40):
        _rule(conn, f"rule-{i:02d}", body="y" * 400, updated=T0 + i)
    out = _inject("--budget", "300")
    parsed = json.loads(_inject("--budget", "300", "--format", "json"))
    assert parsed["omitted"] > 0
    assert f"{parsed['omitted']} more approved" in out
    assert "mem_search" in out
    assert "title only" in out          # and what a bare title means


def test_inject_is_silent_about_omissions_when_nothing_was_left_out(conn, memhome):
    _rule(conn, "only-one")
    out = _inject()
    assert "more approved" not in out and "title only" not in out


def test_inject_stays_under_the_hook_output_cap(conn, memhome):
    """Claude Code 2.1.318 replaces a hook's output over 10,000 characters with
    a 2 KB preview and a file path: a briefing that large would arrive as its
    first few rules. Measured on the live CLI, 9,541 characters arrive whole."""
    for i in range(300):
        _rule(conn, f"rule-{i:03d}", title=f"Правило {i}", body="текст правила " * 12,
              updated=T0 + i)
    for budget in ("2000", "20000"):
        out = _inject("--budget", budget)
        assert len(out) < 10_000
        assert "rule-299" in out
    # another consumer of the JSON is not a hook and keeps the budget it asked for
    parsed = json.loads(_inject("--budget", "20000", "--format", "json"))
    assert len(parsed["sections"][0]["items"]) == 300


def test_inject_stays_under_the_cap_with_a_long_list_awaiting_reapproval(conn, memhome):
    for i in range(300):
        _rule(conn, f"rule-{i:03d}", body="текст правила " * 12, updated=T0 + i)
    for i in range(20):
        slug = f"rewritten-{i:02d}-" + "x" * 100
        _rule(conn, slug, trusted=False)
        conn.execute("UPDATE memory_items SET owner_seal = 1 WHERE slug = ?", (slug,))
    conn.commit()
    out = _inject()
    assert len(out) < 10_000
    assert "rewritten-00-" in out and "and at least 15 more (`skillmem review`)" in out
    assert "unapproved memories are NOT shown" in out          # the last note is whole
