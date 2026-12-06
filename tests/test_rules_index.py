"""An index of every approved rule at the start of a session.

The briefing gives the text of the pinned rules; of the others the agent saw
a count and nothing else, so a rule the task did not name (how a deadline is
written, what to do before a kind of file is edited) never arrived. The index
is one line a rule — the record's number and its title — and the text is read
on request (`mem_get` by `id`). A hook's output over 10,000 characters is cut
by Claude Code, and the briefing alone is near that: the index has its own
SessionStart hook. An index longer than a hook may print goes in parts, by
the same hook installed three times (`--page`): asked to call a tool for the
index, the agent did not (four probe runs of four). What three parts cannot
hold is left to the tool `mem_index`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from click.testing import CliRunner

from skillmem import hooks as H
from skillmem import storage as S
from skillmem.cli import main as cli_main
from tests import as_owner, owner_trusts

ROOT = Path(__file__).resolve().parents[1]
T0 = 1_780_000_000


def _rule(conn, slug, *, title=None, body="do it this way", pinned=False, trusted=True,
          kind="feedback"):
    S.upsert(conn, S.MemoryItem(slug=slug, kind=kind, title=title or f"Title of {slug}",
                                body=body, origin="owner"))
    if trusted:
        owner_trusts(conn, slug, trusted=True)
    conn.execute("UPDATE memory_items SET updated_at = ?, pinned = ? WHERE slug = ?",
                 (T0, int(pinned), slug))
    conn.commit()
    return conn.execute("SELECT id FROM memory_items WHERE slug = ?", (slug,)).fetchone()[0]


def _hook(payload=None, env=None, page=None) -> str:
    result = CliRunner().invoke(cli_main, ["hook", "rules-index",
                                           *(["--page", str(page)] if page is not None else [])],
                                input=json.dumps(payload or {"session_id": "s1"}),
                                env=env or {}, catch_exceptions=False)
    assert result.exit_code == 0, result.output
    return result.output


def _context(out: str) -> str:
    spec = json.loads(out)["hookSpecificOutput"]
    assert spec["hookEventName"] == "SessionStart"
    return spec["additionalContext"]


@pytest.fixture
def log(memhome, monkeypatch, tmp_path):
    path = tmp_path / "hooks.log"
    monkeypatch.setenv("SKILLMEM_HOOK_LOG", str(path))
    monkeypatch.delenv("SKILLMEM_BRIEFING_RULES", raising=False)
    return path


@pytest.fixture
def mcp(memhome):
    from skillmem import mcp_server as m
    m._CONN = None
    yield m
    if m._CONN is not None:
        m._CONN.close()
        m._CONN = None


# --------------------------------------------------------------------------- #
# what the index holds
# --------------------------------------------------------------------------- #

def test_one_line_a_rule_number_and_title_in_title_order(conn):
    b = _rule(conn, "b-rule", title="beta: how sums are written")
    a = _rule(conn, "a-rule", title="Alpha:  before a\nconfig is edited")
    index = S.rules_index(conn)
    assert index["total"] == 2 and index["next_offset"] is None
    assert index["lines"] == [f"{a} Alpha: before a config is edited",
                              f"{b} beta: how sums are written"]


def test_pinned_rules_are_in_it_too(conn):
    """Every approved rule: a pinned one the briefing had no room for is
    otherwise named nowhere."""
    _rule(conn, "always", pinned=True)
    _rule(conn, "sometimes")
    assert S.rules_index(conn)["total"] == 2


def test_only_approved_live_rules_that_nothing_replaces(conn):
    _rule(conn, "kept")
    _rule(conn, "agent-wrote", trusted=False)
    _rule(conn, "a-note", kind="note")
    _rule(conn, "gone")
    with as_owner():
        S.soft_delete(conn, "gone", "test")
    _rule(conn, "shelved")
    conn.execute("UPDATE memory_items SET lifecycle = 'archived' WHERE slug = 'shelved'")
    old = _rule(conn, "old")
    _rule(conn, "new")
    conn.execute("UPDATE memory_items SET supersedes_id = ? WHERE slug = 'new'", (old,))
    conn.commit()
    titles = [ln.split(" ", 1)[1] for ln in S.rules_index(conn)["lines"]]
    assert titles == ["Title of kept", "Title of new"]


def test_a_replacement_that_is_not_approved_hides_nothing(conn):
    old = _rule(conn, "old")
    _rule(conn, "new", trusted=False)
    conn.execute("UPDATE memory_items SET supersedes_id = ? WHERE slug = 'new'", (old,))
    conn.commit()
    assert S.rules_index(conn)["lines"] == [f"{old} Title of old"]


def test_the_order_is_of_whole_titles_and_a_title_is_one_clean_line(conn):
    z = _rule(conn, "z", title="x" * 200 + "z")
    a = _rule(conn, "a", title="x" * 200 + "a")
    odd = _rule(conn, "odd", title="a\x1b[31m b\x00c\u202ed\r\ne")
    lines = S.rules_index(conn)["lines"]
    assert [int(ln.split()[0]) for ln in lines] == [odd, a, z]
    assert lines[0] == f"{odd} a [31m b c d e"


def test_a_title_that_is_not_text_costs_one_rule_not_the_index(conn):
    """Megabytes after a NUL are not read, and bytes that are not UTF-8 do
    not raise."""
    big = _rule(conn, "big", title="t")
    bad = _rule(conn, "bad", title="t")
    conn.execute("UPDATE memory_items SET title = ? WHERE id = ?", ("a\x00" + "я" * 3_000_000, big))
    conn.execute("UPDATE memory_items SET title = CAST(? AS TEXT) WHERE id = ?", (b"ok \xff\xfe", bad))
    odd = _rule(conn, "odd", title="t")
    conn.execute("PRAGMA ignore_check_constraints = ON")
    conn.execute("UPDATE memory_items SET title = '', slug = CAST(? AS TEXT) WHERE id = ?",
                 (b"slug-\xff", odd))
    conn.commit()
    seen = []
    conn.set_trace_callback(None)
    real = S._index_title
    S._index_title = lambda t: seen.append(len(t) if isinstance(t, (bytes, str)) else 0) or real(t)
    try:
        lines = S.rules_index(conn)["lines"]
    finally:
        S._index_title = real
    assert max(seen) <= S._INDEX_TITLE_READ
    assert len(lines) == 3 and lines[0].startswith(f"{big} a я") and lines[1].startswith(f"{bad} ok")
    assert lines[2].startswith(f"{odd} slug-")
    assert all(len(ln) <= S.INDEX_LINE_CHARS + 12 for ln in lines)


def test_a_title_never_spends_more_than_a_line(conn):
    _rule(conn, "long", title="x" * 5000)
    (line,) = S.rules_index(conn)["lines"]
    assert len(line) <= S.INDEX_LINE_CHARS + 12 and line.endswith("…")


def test_a_rule_without_a_title_is_listed_by_its_slug(conn):
    rid = _rule(conn, "no-title", title="t")
    conn.execute("UPDATE memory_items SET title = '  ' WHERE slug = 'no-title'")
    conn.commit()
    assert S.rules_index(conn)["lines"] == [f"{rid} no-title"]


def test_pages_cover_every_rule_once(conn):
    for i in range(30):
        _rule(conn, f"r{i:02d}", title=f"rule number {i:02d} " + "w" * 40)
    seen, offset, pages = [], 0, 0
    while offset is not None:
        page = S.rules_index(conn, offset=offset, max_chars=500)
        assert page["total"] == 30 and page["offset"] == offset
        assert sum(len(ln) + 1 for ln in page["lines"]) <= 500
        seen += page["lines"]
        offset = page["next_offset"]
        pages += 1
    assert pages > 1 and len(seen) == len(set(seen)) == 30


def test_a_page_too_small_for_a_line_still_moves_on(conn):
    _rule(conn, "a")
    _rule(conn, "b")
    page = S.rules_index(conn, max_chars=3)
    assert len(page["lines"]) == 1 and page["next_offset"] == 1


def test_an_offset_past_the_end_is_an_empty_page(conn):
    _rule(conn, "a")
    page = S.rules_index(conn, offset=7)
    assert page["lines"] == [] and page["next_offset"] is None and page["total"] == 1
    assert S.rules_index(conn, offset=-3)["offset"] == 0


# --------------------------------------------------------------------------- #
# the hook
# --------------------------------------------------------------------------- #

def test_the_hook_prints_the_index_and_how_to_read_a_rule(conn, log):
    rid = _rule(conn, "sums", title="Sums in thousands", body="RULE-TEXT")
    out = _context(_hook())
    assert f"{rid} Sums in thousands" in out.splitlines()
    assert "RULE-TEXT" not in out and "sums" not in out.replace("Sums", "")
    assert "mem_get" in out and "`id`" in out


def test_the_hook_says_nothing_without_rules(conn, log):
    _rule(conn, "a-note", kind="note")
    _rule(conn, "agent-wrote", trusted=False)
    assert _hook() == ""
    (event,) = [json.loads(ln) for ln in log.read_text().splitlines()]
    assert event["hook"] == "rules-index" and event["status"] == "skip" and event["reason"]


@pytest.mark.parametrize("mode", ["pinned", "all"])
def test_the_hook_is_silent_in_the_modes_that_were(conn, log, mode):
    """`pinned` is the briefing as it was, with no index; `all` already gives
    every rule's text."""
    _rule(conn, "sometimes")
    assert _hook(env={"SKILLMEM_BRIEFING_RULES": mode}) == ""
    (event,) = [json.loads(ln) for ln in log.read_text().splitlines()]
    assert event["status"] == "skip" and mode in event["reason"]


def _numbers(text):
    return [int(m.group(1)) for m in re.finditer(r"(?m)^\d+ rule (\d+)", text)]


def test_an_index_too_long_for_a_hook_goes_in_parts(conn, log):
    for i in range(500):
        _rule(conn, f"r{i:03d}", title=f"rule {i:03d} " + "ж" * 26)
    parts = [_context(_hook(page=k)) for k in (1, 2, 3)]
    assert all(H._hook_chars(part) <= H.INDEX_HOOK_CHARS for part in parts)
    assert sum((_numbers(part) for part in parts), []) == list(range(500))   # each once, in order
    assert all(f"part {k} of 3" in part.splitlines()[0] for k, part in enumerate(parts, 1))
    assert "500 in all" in parts[0] and all("mem_get" in part for part in parts)
    # each part says which rules it lists; the first, where the tool takes up
    # if the other parts do not arrive (one hook of three installed, a timeout)
    n1, n2 = len(_numbers(parts[0])), len(_numbers(parts[1]))
    assert f"the first {n1} are here" in parts[0] and f"offset={n1}" in parts[0]
    assert f"Rules {n1 + 1}-{n1 + n2} of the owner's 500" in parts[1]
    assert f"Rules {n1 + n2 + 1}-500 of the owner's 500" in parts[2]
    assert "mem_index" not in parts[1] + parts[2]        # nothing is left for the tool
    assert _hook() == _hook(page=1) != ""            # no option is the first part
    events = [json.loads(ln) for ln in log.read_text().splitlines()]
    assert [e["status"] for e in events] == ["ok"] * 5
    assert sum(e["listed"] for e in events[:3]) == 500 and events[0]["pages"] == 3


def _utf16(text):
    return len(text.encode("utf-16-le")) // 2


def test_the_split_at_the_limit_and_one_character_over():
    head = len(H._index_head(1, 1, 1, 80, 80))
    lines = [f"{i} " + "x" * 90 for i in range(100, 180)]
    pad = H.INDEX_HOOK_CHARS - head - len("\n".join(lines))
    assert 0 < pad < 3000
    fits = lines[:-1] + [lines[-1] + "y" * pad]
    (one,) = H._index_parts(fits, 80)
    assert _utf16(one[0]) == H.INDEX_HOOK_CHARS and one[1] == 80
    over = fits[:-1] + [fits[-1] + "y"]
    two = H._index_parts(over, 80)
    assert len(two) == 2 and sum(n for _, n in two) == 80
    assert "80 in all" in two[0][0] and "in part 2," in two[0][0] and "part 1 of 2" in two[0][0]
    assert all(_utf16(text) <= H.INDEX_HOOK_CHARS for text, _ in two)


@pytest.mark.parametrize("title", ["x" * 160 + "…", "\U0001F600" * 160 + "…", "ж" * 35, "я"])
@pytest.mark.parametrize("count", [1, 7, 61, 230, 700, 5000])
def test_no_part_is_over_the_limit_and_the_parts_are_the_list(title, count):
    lines = [f"{100000 + i} {title}" for i in range(count)]
    parts = H._index_parts(lines, count)
    assert 1 <= len(parts) <= H.INDEX_HOOK_PAGES
    assert all(_utf16(text) <= H.INDEX_HOOK_CHARS for text, _ in parts)
    listed = sum(n for _, n in parts)
    got = [ln for text, _ in parts for ln in text.splitlines() if ln[:6].isdigit()]
    assert got == lines[:listed]
    last = parts[-1][0].splitlines()[-1]
    if listed < count:
        assert f"{count - listed} more" in last and f"offset={listed}" in last
    else:
        assert "more approved rule" not in last


def test_a_part_the_index_does_not_have_prints_nothing(conn, log):
    _rule(conn, "one")
    for absent in (2, 3, 0, -1, "x", "", 10**9):
        assert _hook(page=absent) == "", absent
    events = [json.loads(ln) for ln in log.read_text().splitlines()]
    assert [e["status"] for e in events] == ["skip"] * 7 and all(e["reason"] for e in events)
    assert [e["page"] for e in events[:3]] == ["2", "3", "0"] and events[0]["pages"] == 1
    assert "part" not in _context(_hook()).splitlines()[0]      # one part is not numbered


def test_what_three_parts_cannot_hold_is_left_to_the_tool(conn, log, mcp):
    """The last part says how many rules are not listed and where the tool
    takes up: the same list, the same positions."""
    for i in range(900):
        _rule(conn, f"r{i:03d}", title=f"rule {i:03d} " + "ж" * 26)
    parts = [_context(_hook(page=k)) for k in (1, 2, 3)]
    assert all(H._hook_chars(part) <= H.INDEX_HOOK_CHARS for part in parts)
    shown = sum((_numbers(part) for part in parts), [])
    assert shown == list(range(len(shown))) and 0 < len(shown) < 900
    assert "900 in all" in parts[0] and f"offset={len(_numbers(parts[0]))}" in parts[0]
    tail = parts[2].splitlines()[-1]
    assert f"{900 - len(shown)} more" in tail and f"offset={len(shown)}" in tail and "mem_index" in tail
    assert len(shown) > 600                              # the parts are filled, not just started
    (rest,) = mcp.TOOL_HANDLERS["mem_index"]({"offset": len(shown)})
    assert _numbers(rest.text)[0] == len(shown)
    assert _hook(page=4) == ""


def test_what_the_hook_prints_fits_a_hook(conn, log):
    """Under Claude Code's 10,000 characters, with a margin, at the largest
    index that is still printed."""
    for i in range(260):
        _rule(conn, f"r{i:03d}", title=f"rule {i:03d} " + "ж" * 20)
    out = _context(_hook())
    assert "rule 000" in out and "rule 259" in out and "part" not in out.splitlines()[0]
    assert len(out) <= H.INDEX_HOOK_CHARS < 10_000


def test_the_limit_is_counted_as_the_client_counts_it(conn, log):
    """A character outside the basic plane is two to Claude Code."""
    for i in range(200):
        _rule(conn, f"r{i:03d}", title=f"rule {i:03d} " + "\U0001F600" * 25)
    parts = [_context(_hook(page=k)) for k in (1, 2)]
    # 200 lines of 37 characters fit one part as Python counts; of 62, two
    assert len(parts[0]) < 6_500 and _utf16(parts[0]) <= H.INDEX_HOOK_CHARS
    assert _numbers(parts[0] + "\n" + parts[1]) == list(range(200)) and _numbers(parts[1])


def test_the_index_changes_nothing_in_the_database(conn, log, mcp):
    _rule(conn, "sums")
    rid = conn.execute("SELECT id FROM memory_items").fetchone()[0]
    before = list(conn.iterdump())          # every table, and the schema
    _hook()
    mcp.TOOL_HANDLERS["mem_index"]({})
    mcp.TOOL_HANDLERS["mem_get"]({"id": rid})
    assert list(conn.iterdump()) == before


# --------------------------------------------------------------------------- #
# the tools
# --------------------------------------------------------------------------- #

def test_mem_index_gives_the_lines_and_the_way_on(conn, mcp):
    ids = [_rule(conn, f"r{i:03d}", title=f"rule {i:03d} " + "w" * 60) for i in range(400)]
    (first,) = mcp.TOOL_HANDLERS["mem_index"]({})
    lines = first.text.splitlines()
    assert f"{ids[0]} rule 000 " + "w" * 60 in lines
    assert len(first.text) <= S.INDEX_PAGE_CHARS + 400
    assert "400" in lines[0] and "mem_get" in lines[0]
    shown = sum(1 for ln in lines if re.match(r"\d+ rule \d", ln))
    assert 0 < shown < 400 and f"offset={shown}" in lines[-1]
    (rest,) = mcp.TOOL_HANDLERS["mem_index"]({"offset": shown})
    assert f"{ids[-1]} rule 399 " + "w" * 60 in rest.text.splitlines()
    assert "offset=" not in rest.text.splitlines()[-1]


def test_mem_index_takes_the_offset_as_a_string_too(conn, mcp):
    ids = [_rule(conn, f"r{i}", title=f"rule {i}") for i in range(8)]
    (page,) = mcp.TOOL_HANDLERS["mem_index"]({"offset": "5"})
    assert page.text.splitlines()[1:] == [f"{ids[i]} rule {i}" for i in (5, 6, 7)]
    assert "6-8 of 8" in page.text.splitlines()[0]


def test_mem_index_without_rules_says_so(conn, mcp):
    (only,) = mcp.TOOL_HANDLERS["mem_index"]({"offset": "nonsense"})
    assert "no approved rules" in only.text.lower()


def test_mem_get_reads_a_rule_by_the_number_in_the_index(conn, mcp):
    rid = _rule(conn, "sums", body="three lines in thousands")
    got = json.loads(mcp.TOOL_HANDLERS["mem_get"]({"id": rid})[0].text)
    assert got["slug"] == "sums" and got["body"] == "three lines in thousands"
    as_text = json.loads(mcp.TOOL_HANDLERS["mem_get"]({"id": str(rid)})[0].text)
    assert as_text["slug"] == "sums"


def test_mem_get_by_number_refuses_what_is_not_there(conn, mcp):
    rid = _rule(conn, "gone")
    with as_owner():
        S.soft_delete(conn, "gone", "test")
    live = _rule(conn, "live")
    for bad in (rid, 99999, "x", True, 1.5, f"+{live}", f"{live}_0", "٣", "9" * 40, -live):
        got = mcp.TOOL_HANDLERS["mem_get"]({"id": bad})
        assert isinstance(got, mcp._Err), bad
    assert isinstance(mcp.TOOL_HANDLERS["mem_get"]({}), mcp._Err)


def test_mem_get_with_a_number_and_a_slug_of_two_records_reads_neither(conn, mcp):
    a = _rule(conn, "a")
    _rule(conn, "b")
    assert isinstance(mcp.TOOL_HANDLERS["mem_get"]({"id": a, "slug": "b"}), mcp._Err)
    both = json.loads(mcp.TOOL_HANDLERS["mem_get"]({"id": a, "slug": "a"})[0].text)
    assert both["slug"] == "a"


def test_mem_get_by_number_frames_an_unapproved_record_as_by_slug(conn, mcp):
    rid = _rule(conn, "agent-wrote", title="AGENT TITLE", body="AGENT-TEXT", trusted=False)
    by_id = json.loads(mcp.TOOL_HANDLERS["mem_get"]({"id": rid})[0].text)
    by_slug = json.loads(mcp.TOOL_HANDLERS["mem_get"]({"slug": "agent-wrote"})[0].text)
    assert by_id == by_slug and by_id["trusted"] is False
    assert by_id["title"] != "AGENT TITLE" and "AGENT-TEXT" in by_id["body"]
    assert by_id["body"] != "AGENT-TEXT"                # inside the frame


def test_mem_get_by_number_never_returns_another_record(conn, mcp, monkeypatch):
    """The slug is looked up, then read: a record that took the slug in
    between is not the one asked for."""
    a = _rule(conn, "a")
    real = S.read_record

    def swapped(c, slug, **kw):
        record = real(c, slug, **kw)
        record["item"].id = a + 1000
        return record

    monkeypatch.setattr(S, "read_record", swapped)
    assert isinstance(mcp.TOOL_HANDLERS["mem_get"]({"id": a}), mcp._Err)


def test_the_schema_takes_the_number_as_the_model_may_send_it(mcp):
    schema = next(t.inputSchema for t in mcp.TOOLS if t.name == "mem_get")
    assert set(schema["properties"]["id"]["type"]) == {"integer", "string"}
    # (neither field is required by the schema: the API takes no `anyOf` at
    # the top of a tool's schema, and the handler says which is missing)
    assert "required" not in schema
    offset = next(t.inputSchema for t in mcp.TOOLS if t.name == "mem_index")
    assert set(offset["properties"]["offset"]["type"]) == {"integer", "string"}


def test_an_empty_number_beside_a_slug_is_no_number(conn, mcp):
    _rule(conn, "sums")
    for empty in ("", "  ", None):
        got = json.loads(mcp.TOOL_HANDLERS["mem_get"]({"slug": "sums", "id": empty})[0].text)
        assert got["slug"] == "sums"


def test_an_error_does_not_send_back_all_it_was_sent(conn, mcp):
    (err,) = mcp.TOOL_HANDLERS["mem_get"]({"id": "9" * 100_000})
    assert len(err.text) < 200
    (err,) = mcp.TOOL_HANDLERS["mem_get"]({"slug": "x" * 100_000, "id": " "})
    assert len(err.text) < 300


def test_mem_get_takes_the_slug_as_before(conn, mcp):
    _rule(conn, "sums")
    assert json.loads(mcp.TOOL_HANDLERS["mem_get"]({"slug": "sums"})[0].text)["slug"] == "sums"


# --------------------------------------------------------------------------- #
# the briefing beside it, and the installation
# --------------------------------------------------------------------------- #

def _inject(*args):
    result = CliRunner().invoke(cli_main, ["inject", *args], catch_exceptions=False)
    assert result.exit_code == 0
    return result.output


def test_the_briefing_says_the_other_rules_are_in_the_index(conn, memhome, monkeypatch):
    monkeypatch.delenv("SKILLMEM_BRIEFING_RULES", raising=False)
    _rule(conn, "always", pinned=True)
    _rule(conn, "sometimes", body="UNPINNED-TEXT")
    assert S.briefing(conn)["rules"] == "index" and S.briefing(conn)["rules_by_search"] == 1
    out = _inject()
    (line,) = [ln for ln in out.splitlines() if "1 more approved rule " in ln]
    assert "index" in line and "mem_index" in line and "search only" not in line
    assert "UNPINNED-TEXT" not in out and "sometimes" not in out


def test_the_briefing_as_it_was_is_one_setting_away(conn, memhome, monkeypatch):
    _rule(conn, "always", pinned=True)
    _rule(conn, "sometimes")
    (line,) = [ln for ln in _inject("--rules", "pinned").splitlines()
               if "1 more approved rule " in ln]
    assert "found by search only" in line and "mem_index" not in line
    monkeypatch.setenv("SKILLMEM_BRIEFING_RULES", "pinned")
    assert "found by search only" in _inject()


def test_init_over_an_installation_with_one_index_hook_adds_the_other_two(fakehome):
    first = CliRunner().invoke(cli_main, ["init", "--claude-code"], catch_exceptions=False)
    assert first.exit_code == 0, first.output
    path = fakehome / ".claude" / "settings.json"
    settings = json.loads(path.read_text(encoding="utf-8"))
    for group in settings["hooks"]["SessionStart"]:
        group["hooks"] = [h for h in group["hooks"] if "--page" not in h["command"]]
    settings["hooks"]["SessionStart"] = [g for g in settings["hooks"]["SessionStart"] if g["hooks"]]
    path.write_text(json.dumps(settings), encoding="utf-8")
    again = CliRunner().invoke(cli_main, ["init", "--claude-code"], catch_exceptions=False)
    assert again.exit_code == 0, again.output
    commands = [h["command"] for g in json.loads(path.read_text(encoding="utf-8"))["hooks"]
                ["SessionStart"] for h in g["hooks"]]
    index = sorted(c.split("rules-index")[1].strip() for c in commands if "rules-index" in c)
    assert index == ["", "--page 2", "--page 3"]


def test_init_and_the_plugin_install_the_hook_after_the_briefing(fakehome):
    result = CliRunner().invoke(cli_main, ["init", "--claude-code"], catch_exceptions=False)
    assert result.exit_code == 0, result.output
    settings = json.loads((fakehome / ".claude" / "settings.json").read_text(encoding="utf-8"))
    installed = [h["command"] for g in settings["hooks"]["SessionStart"] for h in g["hooks"]]
    shipped = [h["command"] for g in json.loads(
        (ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]["SessionStart"]
        for h in g["hooks"]]
    for commands in (installed, shipped):
        at = [i for i, c in enumerate(commands) if "hook rules-index" in c]
        briefing = [i for i, c in enumerate(commands) if " inject " in c]
        assert len(at) == H.INDEX_HOOK_PAGES == 3 and len(briefing) == 1, commands
        assert at[0] > briefing[0]
        assert [commands[i].split("rules-index")[1].strip() for i in at] == ["", "--page 2", "--page 3"]
