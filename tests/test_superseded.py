"""A rule another approved record replaces is no longer handed out.

In a pilot of 24 tasks an old rule ("sums in thousands") was the first result
of every search and the rule that replaced it was the fifth: nothing in the
database said one stood for the other. `supersedes_id` was in the schema and
unused. A record now names the one it replaces (`skillmem supersede NEW OLD`,
`mem_update` with `supersedes`); once the new one is approved, the old one
leaves the briefing and the hooks' output and goes to the end of a search.

Cyrillic fixtures are intentional, as in test_hooks.py.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from skillmem import storage as S
from skillmem.cli import main as cli_main
from tests import as_owner, owner_trusts

PROMPT = "сделай сводку продаж за вчера, суммы и возвраты"
OLD, NEW = "svodka-v-tysyachah", "svodka-v-rublyah"


@pytest.fixture(autouse=True)
def _doctor_checks_no_model(monkeypatch):
    """`skillmem doctor` loads the embedding model to say whether it is there,
    and downloads it (220 MB) when it is not. These tests ask doctor about the
    briefing; they must not reach the network or write outside the test's
    directory."""
    from skillmem import cli
    monkeypatch.setattr(cli, "_semantic_report", lambda: {"status": "not checked in tests"})


@pytest.fixture
def db(memhome: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.setenv("SKILLMEM_HOOK_LOG", str(tmp_path / "hooks.log"))
    monkeypatch.setenv("SKILLMEM_AUTO_RECALL_MIN_COSINE", "0")
    path = memhome / "memory.db"
    conn = S.connect(path)
    S.init_schema(conn)
    for slug, kind, title, body in (
        (OLD, "feedback", "Сводка продаж: суммы в тысячах",
         "В сводке продаж суммы писать в тысячах рублей. Сводка продаж, сводка продаж."),
        (NEW, "feedback", "Сводка продаж: суммы в рублях целиком",
         "В сводке суммы писать в рублях целиком, вместо прежнего формата."),
        ("skill-svodka-staraya", "skill", "Как собрать сводку продаж по-старому",
         "Сводка продаж: выручка минус возвраты, суммы из кассы."),
        ("skill-svodka-novaya", "skill", "Как собрать сводку продаж",
         "Суммы и возвраты из учётной системы."),
    ):
        S.upsert(conn, S.MemoryItem(slug=slug, kind=kind, title=title, body=body,
                                    origin="owner"))
        owner_trusts(conn, slug, trusted=True)
    conn.execute("UPDATE memory_items SET pinned = 1 WHERE kind = 'feedback'")
    conn.commit()
    conn.close()
    return path


def _conn(db: Path):
    conn = S.connect(db)
    S.init_schema(conn)
    return conn


def _replace(db: Path, new: str = NEW, old: str | None = OLD):
    conn = _conn(db)
    with as_owner():
        result = S.set_supersedes(conn, new, old)
    conn.commit()
    conn.close()
    return result


def _hook(db: Path, name: str, payload: dict) -> str:
    result = CliRunner().invoke(cli_main, ["--db", str(db), "hook", name],
                                input=json.dumps(payload, ensure_ascii=False),
                                catch_exceptions=False)
    assert result.exit_code == 0, result.output
    return result.output


def _cli(db: Path, *args: str, ok: bool | None = True):
    result = CliRunner().invoke(cli_main, ["--db", str(db), *args], catch_exceptions=False)
    assert ok is None or (result.exit_code == 0) == ok, result.output
    return result.output


# --- where a replaced record no longer goes -----------------------------------


def test_before_the_mark_both_rules_are_handed_out(db):
    assert f"[{OLD}]" in _cli(db, "inject") and f"[{NEW}]" in _cli(db, "inject")
    out = _hook(db, "auto-recall", {"prompt": PROMPT, "session_id": "s1"})
    assert f"[{OLD}]" in out and f"[{NEW}]" in out


def test_a_replaced_rule_leaves_the_briefing(db):
    _replace(db)
    out = _cli(db, "inject")
    assert f"[{NEW}]" in out and OLD not in out


def test_a_replaced_rule_is_not_counted_as_found_by_search(db):
    conn = _conn(db)
    conn.execute("UPDATE memory_items SET pinned = 0 WHERE slug = ?", (OLD,))
    conn.commit()
    assert S.briefing(conn)["rules_by_search"] == 1
    conn.close()
    _replace(db)
    conn = _conn(db)
    assert S.briefing(conn)["rules_by_search"] == 0
    conn.close()


def test_a_replaced_rule_leaves_auto_recall(db):
    _replace(db)
    out = _hook(db, "auto-recall", {"prompt": PROMPT, "session_id": "s1"})
    assert f"[{NEW}]" in out and OLD not in out


def test_a_replaced_skill_leaves_auto_recall(db):
    _replace(db, "skill-svodka-novaya", "skill-svodka-staraya")
    out = _hook(db, "auto-recall", {"prompt": PROMPT, "session_id": "s1"})
    assert "[skill-svodka-novaya]" in out and "skill-svodka-staraya" not in out


def test_a_replaced_rule_leaves_tool_recall(db):
    call = {"tool_name": "Bash", "session_id": "s2",
            "tool_input": {"command": "сводка продаж суммы"}}
    assert f"[{OLD}]" in _hook(db, "tool-recall", call)
    _replace(db)
    out = _hook(db, "tool-recall", {**call, "session_id": "s3"})
    assert f"[{NEW}]" in out and OLD not in out


def test_a_replaced_rule_goes_to_the_end_of_a_search_and_says_what_replaced_it(db):
    conn = _conn(db)
    before = [h["slug"] for h in S.search(conn, "сводка продаж суммы", kind="feedback")]
    assert before[0] == OLD                       # the stronger match of the two
    conn.close()
    _replace(db)
    conn = _conn(db)
    hits = S.search(conn, "сводка продаж суммы", kind="feedback")
    assert [h["slug"] for h in hits] == [NEW, OLD]
    assert hits[1]["superseded_by"] == NEW and "superseded_by" not in hits[0]
    assert [h["rank"] for h in hits] == [1, 2]
    conn.close()


def test_a_replaced_rule_is_past_the_limit_when_others_fill_it(db):
    _replace(db)
    conn = _conn(db)
    assert [h["slug"] for h in S.search(conn, "сводка продаж суммы", kind="feedback",
                                        limit=1)] == [NEW]
    conn.close()


def test_a_replaced_skill_goes_to_the_end_of_recall(db):
    conn = _conn(db)
    assert S.recall_skills(conn, "сводка продаж", auto_reinforce=False)[0]["slug"] \
        == "skill-svodka-staraya"
    conn.close()
    _replace(db, "skill-svodka-novaya", "skill-svodka-staraya")
    conn = _conn(db)
    found = S.recall_skills(conn, "сводка продаж", auto_reinforce=False)
    assert [r["slug"] for r in found] == ["skill-svodka-novaya", "skill-svodka-staraya"]
    assert found[1]["superseded_by"] == "skill-svodka-novaya"
    conn.close()


def test_the_cli_search_marks_it(db):
    _replace(db)
    out = _cli(db, "search", "сводка продаж суммы", "--kind", "feedback")
    assert out.index(NEW) < out.index(f"] {OLD}")
    assert f"[superseded by {NEW}]" in out


def test_a_read_by_slug_still_finds_it_and_says_so(db):
    _replace(db)
    out = _cli(db, "cat", OLD)
    assert "суммы писать в тысячах" in out and f"superseded_by={NEW}" in out
    assert f"supersedes={OLD}" in _cli(db, "cat", NEW)


# --- when the mark holds --------------------------------------------------------


def _unapproved(db: Path, slug: str = "svodka-ot-agenta") -> None:
    conn = _conn(db)
    S.upsert(conn, S.MemoryItem(slug=slug, kind="feedback", origin="agent",
                                title="Сводка продаж: суммы в долларах",
                                body="В сводке продаж суммы писать в долларах."))
    conn.commit()
    conn.close()


def test_an_unapproved_record_replaces_nothing(db):
    """Or an agent could take the owner's rule out of every channel."""
    _unapproved(db)
    conn = _conn(db)
    assert S.set_supersedes(conn, "svodka-ot-agenta", OLD, surface="mcp")["changed"]
    conn.commit()
    assert S.superseded(conn) == {}
    conn.close()
    assert f"[{OLD}]" in _cli(db, "inject")
    assert f"[{OLD}]" in _hook(db, "auto-recall", {"prompt": PROMPT, "session_id": "s1"})


def test_it_replaces_once_the_owner_approves_it(db):
    _unapproved(db)
    conn = _conn(db)
    S.set_supersedes(conn, "svodka-ot-agenta", OLD, surface="mcp")
    shown = S.get(conn, "svodka-ot-agenta")
    owner_trusts(conn, "svodka-ot-agenta", trusted=True, expect_supersedes=shown.supersedes_id)
    conn.commit()
    assert S.superseded(conn) == {OLD: "svodka-ot-agenta"}
    conn.close()


def test_an_approval_that_names_no_mark_does_not_approve_one(db):
    """A caller written before the mark existed shows the text and approves by
    its hash. It showed no mark, so a record that carries one is refused: or
    the mark would ride in on an approval of the words alone."""
    _unapproved(db)
    conn = _conn(db)
    seen = S.get(conn, "svodka-ot-agenta")
    S.set_supersedes(conn, "svodka-ot-agenta", OLD, surface="mcp")
    conn.commit()
    with as_owner():
        for kw in ({}, {"expect_hash": seen.content_hash, "expect_kind": seen.kind}):
            with pytest.raises(S.MemoryConflict, match="replaces a record"):
                S.set_trust(conn, "svodka-ot-agenta", trusted=True, **kw)
        assert S.superseded(conn) == {}
        # withdrawing approval asks nothing about the mark
        S.set_supersedes(conn, NEW, OLD)
        assert S.set_trust(conn, NEW, trusted=False).trusted_at is None
    conn.close()


@pytest.mark.parametrize("gone", ["deleted", "archived", "untrusted", "unmarked"])
def test_the_old_rule_comes_back_when_the_new_one_goes(db, gone):
    _replace(db)
    conn = _conn(db)
    with as_owner():
        if gone == "deleted":
            S.soft_delete(conn, NEW, "test")
        elif gone == "archived":
            S.set_pinned(conn, NEW, False)
            S.set_archived(conn, NEW, True)
        elif gone == "untrusted":
            S.set_trust(conn, NEW, trusted=False)
        else:
            assert S.set_supersedes(conn, NEW, None) == {
                "slug": NEW, "supersedes": None, "changed": True}
    conn.commit()
    assert S.superseded(conn) == {}
    conn.close()
    assert f"[{OLD}]" in _cli(db, "inject")


def test_an_agent_cannot_change_the_mark_of_the_owners_record(db):
    conn = _conn(db)
    with pytest.raises(S.SealedRecord):
        S.set_supersedes(conn, NEW, OLD, surface="mcp")
    _replace(db)
    with pytest.raises(S.SealedRecord):
        S.set_supersedes(conn, NEW, None, surface="mcp")
    with pytest.raises(S.SealedRecord):
        S.set_supersedes(conn, NEW, "skill-svodka-novaya", surface="cli")   # no terminal
    assert S.superseded(conn) == {OLD: NEW}
    conn.close()


def test_the_same_mark_again_is_not_a_change_and_is_not_refused(db):
    _replace(db)
    conn = _conn(db)
    assert S.set_supersedes(conn, NEW, OLD, surface="mcp") == {
        "slug": NEW, "supersedes": OLD, "changed": False}
    conn.close()


def test_what_cannot_be_marked(db):
    conn = _conn(db)
    with as_owner():
        assert S.set_supersedes(conn, "no-such", OLD) is None
        with pytest.raises(ValueError, match="not found"):
            S.set_supersedes(conn, NEW, "no-such")
        with pytest.raises(ValueError, match="itself"):
            S.set_supersedes(conn, NEW, NEW)
        S.set_supersedes(conn, NEW, OLD)
        with pytest.raises(ValueError, match="replaces"):
            S.set_supersedes(conn, OLD, NEW)                 # a circle hides both
        S.soft_delete(conn, "skill-svodka-staraya", "test")
        with pytest.raises(ValueError, match="not found"):
            S.set_supersedes(conn, "skill-svodka-novaya", "skill-svodka-staraya")
    conn.close()


def test_a_longer_circle_is_refused_too(db):
    conn = _conn(db)
    with as_owner():
        S.set_supersedes(conn, NEW, OLD)
        S.set_supersedes(conn, "skill-svodka-novaya", NEW)
        with pytest.raises(ValueError, match="replaces"):
            S.set_supersedes(conn, OLD, "skill-svodka-novaya")
    conn.close()


def test_a_chain_hides_every_link_but_the_last(db):
    conn = _conn(db)
    with as_owner():
        S.set_supersedes(conn, NEW, OLD)
        S.set_supersedes(conn, "skill-svodka-novaya", NEW)
    conn.commit()
    assert S.superseded(conn) == {OLD: NEW, NEW: "skill-svodka-novaya"}
    conn.close()
    out = _cli(db, "inject")
    assert f"[{OLD}]" not in out and f"[{NEW}]" not in out and OLD not in out
    # the last link is not pinned, and the briefing says a pinned rule went that way
    assert f"{NEW} (now skill-svodka-novaya)" in out


def test_a_text_change_keeps_the_mark(db):
    _replace(db)
    conn = _conn(db)
    with as_owner():
        S.upsert(conn, S.MemoryItem(slug=NEW, kind="feedback", origin="owner",
                                    title="Сводка продаж: в рублях", body="В рублях целиком."),
                 surface="cli", reason="короче")
    conn.commit()
    assert S.superseded(conn) == {OLD: NEW}
    conn.close()


# --- approval covers the mark ----------------------------------------------------


def test_approval_fails_when_the_mark_changed_since_it_was_shown(db):
    _unapproved(db)
    conn = _conn(db)
    seen = S.get(conn, "svodka-ot-agenta")
    assert seen.supersedes_id is None
    S.set_supersedes(conn, "svodka-ot-agenta", OLD, surface="mcp")
    conn.commit()
    with as_owner(), pytest.raises(S.MemoryConflict, match="changed since"):
        S.set_trust(conn, "svodka-ot-agenta", trusted=True, expect_hash=seen.content_hash,
                    expect_supersedes=seen.supersedes_id)
    assert S.superseded(conn) == {}
    conn.close()


def test_trust_shows_what_the_record_replaces_before_asking(db, at_terminal):
    _unapproved(db)
    conn = _conn(db)
    S.set_supersedes(conn, "svodka-ot-agenta", OLD, surface="mcp")
    conn.commit()
    conn.close()
    result = CliRunner().invoke(cli_main, ["--db", str(db), "trust", "svodka-ot-agenta"],
                                input="y\n", catch_exceptions=False)
    assert result.exit_code == 0, result.output
    assert f"REPLACES: {OLD}" in result.output
    assert result.output.index("REPLACES") < result.output.index("Approve this text")


def test_review_shows_what_the_record_replaces(db, at_terminal):
    _unapproved(db)
    conn = _conn(db)
    S.set_supersedes(conn, "svodka-ot-agenta", OLD, surface="mcp")
    conn.commit()
    conn.close()
    result = CliRunner().invoke(cli_main, ["--db", str(db), "review"], input="y\n",
                                catch_exceptions=False)
    assert f"REPLACES: {OLD}" in result.output and "Approved 1 of 1" in result.output
    conn = _conn(db)
    assert S.superseded(conn) == {OLD: "svodka-ot-agenta"}
    conn.close()


def _stop_and_reply(db: Path, tmp_path: Path, between=None) -> tuple[str, str]:
    transcript = tmp_path / "t.jsonl"
    transcript.write_text('{"timestamp": "2020-01-01T00:00:00Z"}\n', encoding="utf-8")
    shown = _hook(db, "pending-rules", {"session_id": "s-appr", "transcript_path": str(transcript)})
    if between:
        between()
    return shown, _hook(db, "auto-recall", {"session_id": "s-appr", "prompt": "одобряю"})


def test_the_offer_in_chat_shows_what_the_rule_replaces(db, tmp_path):
    _unapproved(db)
    conn = _conn(db)
    S.set_supersedes(conn, "svodka-ot-agenta", OLD, surface="mcp")
    conn.commit()
    conn.close()
    shown, reply = _stop_and_reply(db, tmp_path)
    message = json.loads(shown)["systemMessage"]
    assert f"заменяет / replaces: {OLD}" in message
    assert "approved 1" in reply
    conn = _conn(db)
    assert S.superseded(conn) == {OLD: "svodka-ot-agenta"}
    conn.close()


def test_a_mark_set_after_the_offer_is_not_approved_with_it(db, tmp_path):
    _unapproved(db)

    def mark():
        conn = _conn(db)
        S.set_supersedes(conn, "svodka-ot-agenta", OLD, surface="mcp")
        conn.commit()
        conn.close()

    shown, reply = _stop_and_reply(db, tmp_path, between=mark)
    assert "replaces" not in json.loads(shown)["systemMessage"]
    assert "changed since shown, not approved: svodka-ot-agenta" in reply
    conn = _conn(db)
    assert S.superseded(conn) == {}
    conn.close()


# --- the ways to mark --------------------------------------------------------------


def test_the_cli_marks_and_unmarks(db, at_terminal):
    assert f"{NEW} supersedes {OLD}" in _cli(db, "supersede", NEW, OLD)
    assert "(already)" in _cli(db, "supersede", NEW, OLD)
    assert OLD not in _cli(db, "inject")
    assert f"{NEW} supersedes nothing" in _cli(db, "supersede", NEW, "--off")
    assert f"[{OLD}]" in _cli(db, "inject")


def test_the_cli_says_when_the_mark_does_not_hold_yet(db, at_terminal):
    _unapproved(db)
    conn = _conn(db)
    conn.execute("UPDATE memory_items SET owner_seal = 0, trusted_at = NULL WHERE slug = ?",
                 ("svodka-ot-agenta",))
    conn.commit()
    conn.close()
    out = _cli(db, "supersede", "svodka-ot-agenta", OLD)
    assert "not approved" in out and "skillmem trust svodka-ot-agenta" in out


def test_the_cli_refuses_without_a_terminal_and_on_nonsense(db):
    assert "owner" in _cli(db, "supersede", NEW, OLD, ok=False)
    assert "not found" in _cli(db, "supersede", "no-such", OLD, ok=False)
    assert _cli(db, "supersede", NEW, ok=False)              # neither OLD nor --off
    assert _cli(db, "supersede", NEW, OLD, "--off", ok=False)


@pytest.fixture
def mcp(db, monkeypatch):
    from skillmem import mcp_server as m
    monkeypatch.setenv("SKILLMEM_DB", str(db))
    m._CONN = None
    yield m
    if m._CONN is not None:
        m._CONN.close()
        m._CONN = None


def _payload(result) -> dict:
    return json.loads(result[0].text)


def test_mem_update_marks_an_agents_own_record(db, mcp):
    _unapproved(db)
    body = "В сводке продаж суммы писать в долларах."
    out = _payload(mcp._tool_update({"slug": "svodka-ot-agenta", "body": body,
                                     "reason": "replaces the old format", "supersedes": OLD}))
    assert out["ok"] and out["supersedes"] == OLD
    got = _payload(mcp._tool_get({"slug": "svodka-ot-agenta"}))
    assert got["supersedes"] == OLD and got["superseded_by"] is None
    # unapproved: the owner's rule is still handed out
    assert _payload(mcp._tool_get({"slug": OLD}))["superseded_by"] is None
    out = _payload(mcp._tool_update({"slug": "svodka-ot-agenta", "body": body,
                                     "reason": "no, it does not", "supersedes": None}))
    assert out["ok"] and out["supersedes"] is None


def test_mem_update_without_the_key_leaves_the_mark(db, mcp):
    _unapproved(db)
    body = "В сводке продаж суммы писать в долларах."
    mcp._tool_update({"slug": "svodka-ot-agenta", "body": body, "reason": "r",
                      "supersedes": OLD})
    out = _payload(mcp._tool_update({"slug": "svodka-ot-agenta", "body": body + " Всегда.",
                                     "reason": "clearer"}))
    assert out["ok"] and "supersedes" not in out
    assert _payload(mcp._tool_get({"slug": "svodka-ot-agenta"}))["supersedes"] == OLD


def test_mem_update_refuses_a_bad_mark_and_changes_nothing(db, mcp):
    _unapproved(db)
    out = _payload(mcp._tool_update({"slug": "svodka-ot-agenta", "body": "another text",
                                     "reason": "r", "supersedes": "no-such"}))
    assert "error" in out and "not found" in out["error"]
    got = _payload(mcp._tool_get({"slug": "svodka-ot-agenta"}))
    assert "долларах" in got["body"] and got["supersedes"] is None     # the text too


def test_mem_update_cannot_mark_the_owners_record(db, mcp):
    conn = _conn(db)
    body = S.get(conn, NEW).body
    conn.close()
    out = _payload(mcp._tool_update({"slug": NEW, "body": body, "reason": "r",
                                     "supersedes": OLD}))
    assert "error" in out and "owner" in out["error"]


def test_mem_get_and_mem_search_say_what_replaced_a_record(db, mcp):
    _replace(db)
    assert _payload(mcp._tool_get({"slug": OLD}))["superseded_by"] == NEW
    results = _payload(mcp._tool_search({"query": "сводка продаж суммы",
                                         "kind": "feedback"}))["results"]
    assert [r["slug"] for r in results] == [NEW, OLD]
    assert results[1]["superseded_by"] == NEW and "superseded_by" not in results[0]


def test_mem_update_names_the_field_in_its_schema(mcp):
    tool = next(t for t in mcp.TOOLS if t.name == "mem_update")
    assert "supersedes" in tool.inputSchema["properties"]
    assert "supersedes" in tool.description


# --- a dump carries the mark ---------------------------------------------------------


def test_export_and_import_keep_the_mark(db, tmp_path, at_terminal):
    _replace(db)
    _cli(db, "export-all", str(tmp_path / "dump"))
    other = tmp_path / "other.db"
    _cli(other, "import-vault", str(tmp_path / "dump"))
    conn = _conn(other)
    assert S.read_record(conn, NEW)["supersedes"] == OLD
    assert S.superseded(conn) == {}          # approval never travels with a dump
    owner_trusts(conn, NEW, trusted=True, expect_supersedes=S.get(conn, NEW).supersedes_id)
    conn.commit()
    assert S.superseded(conn) == {OLD: NEW}
    conn.close()


def test_a_dump_that_says_nothing_of_the_mark_leaves_it(db, tmp_path, at_terminal):
    _cli(db, "export-all", str(tmp_path / "dump"))        # before the mark
    for path in (tmp_path / "dump").rglob("*.md"):
        text = path.read_text(encoding="utf-8")
        assert "\nsupersedes: null\n" in text
        path.write_text(text.replace("\nsupersedes: null\n", "\n"), encoding="utf-8")
    _replace(db)
    _cli(db, "import-vault", str(tmp_path / "dump"))       # a dump made before 0.14
    conn = _conn(db)
    assert S.read_record(conn, NEW)["supersedes"] == OLD
    conn.close()


def test_a_dump_that_says_it_replaces_nothing_clears_the_mark(db, tmp_path, at_terminal):
    _cli(db, "export-all", str(tmp_path / "dump"))        # before the mark: `supersedes: null`
    _replace(db)
    _cli(db, "import-vault", str(tmp_path / "dump"))
    conn = _conn(db)
    assert S.read_record(conn, NEW)["supersedes"] is None
    conn.close()


def test_a_dump_naming_a_record_that_is_not_there_fails_that_file(db, tmp_path, at_terminal):
    _replace(db)
    _cli(db, "export-all", str(tmp_path / "dump"))
    for path in (tmp_path / "dump").rglob("*.md"):
        if f"name: {OLD}\n" in path.read_text(encoding="utf-8"):
            path.unlink()
    other = tmp_path / "other.db"
    out = _cli(other, "import-vault", str(tmp_path / "dump"), ok=None)
    assert "not found: " + OLD in out
    conn = _conn(other)
    assert S.get(conn, NEW) is not None and S.read_record(conn, NEW)["supersedes"] is None
    conn.close()


# --- found in review ------------------------------------------------------------------


def test_a_hook_does_not_show_a_record_replaced_after_it_looked(db, monkeypatch):
    """The list of replaced records is read once, before the searches; a mark
    approved in between is on the row the search returns."""
    _replace(db)
    monkeypatch.setattr(S, "superseded", lambda conn: {})        # the stale read
    out = _hook(db, "auto-recall", {"prompt": PROMPT, "session_id": "s-race"})
    assert f"[{NEW}]" in out and OLD not in out
    out = _hook(db, "tool-recall", {"tool_name": "Bash", "session_id": "s-race-2",
                                    "tool_input": {"command": "сводка продаж суммы"}})
    assert OLD not in out


def test_a_hook_that_cannot_read_the_marks_still_shows_no_replaced_record(db, monkeypatch):
    _replace(db)

    def broken(conn):
        raise RuntimeError("no")
    monkeypatch.setattr(S, "superseded", broken)
    out = _hook(db, "auto-recall", {"prompt": PROMPT, "session_id": "s-broken"})
    assert f"[{NEW}]" in out and OLD not in out


def test_fifty_replaced_records_do_not_keep_the_one_that_holds_out_of_a_search(
        memhome, monkeypatch):
    """An unfiltered search ranks a pool of fifty candidates a signal: replaced
    records moved last after that cut had already filled it."""
    monkeypatch.setenv("MEM_SEMANTIC", "0")
    conn = S.connect(memhome / "memory.db")
    S.init_schema(conn)
    with as_owner():
        for i in range(55):
            S.upsert(conn, S.MemoryItem(slug=f"old-{i:02d}", kind="feedback", origin="owner",
                                        title="сводка продаж сводка продаж",
                                        body="сводка продаж суммы сводка продаж суммы"))
            S.upsert(conn, S.MemoryItem(slug=f"new-{i:02d}", kind="note", origin="owner",
                                        title=f"замена {i}", body="другой текст"))
            S.set_trust(conn, f"new-{i:02d}", trusted=True)
            S.set_supersedes(conn, f"new-{i:02d}", f"old-{i:02d}")
        S.upsert(conn, S.MemoryItem(slug="holds", kind="feedback", origin="owner",
                                    title="формат отчёта", body="в конце одна сводка " + "и ещё слова " * 30))
        S.upsert(conn, S.MemoryItem(slug="skill-holds", kind="skill", origin="owner",
                                    title="как собрать отчёт", body="в конце сводка " + "и ещё слова " * 30))
        for i in range(55):
            S.upsert(conn, S.MemoryItem(slug=f"skill-old-{i:02d}", kind="skill", origin="owner",
                                        title="сводка продаж сводка", body="сводка продаж сводка"))
        conn.commit()
        hits = S.search(conn, "сводка продаж", kind="feedback", limit=1)
        assert [h["slug"] for h in hits] == ["holds"]
        assert S.recall_skills(conn, "сводка продаж", limit=1,
                               auto_reinforce=False)[0]["slug"].startswith("skill-old-")
        for i in range(55):
            S.set_supersedes(conn, f"new-{i:02d}", f"skill-old-{i:02d}")
        conn.commit()
    assert S.recall_skills(conn, "сводка продаж", limit=1, auto_reinforce=False)[0]["slug"] \
        == "skill-holds"
    assert S.search(conn, "сводка продаж", kind="feedback", limit=1)[0]["slug"].startswith("old-")
    conn.close()


def test_a_terminal_write_does_not_approve_a_mark_the_owner_was_not_shown(db, at_terminal):
    """`skillmem write` at a terminal approves the words it writes. An agent's
    mark on that record is not among them."""
    _unapproved(db)
    conn = _conn(db)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(S, "owner_present", lambda: False)
        S.set_supersedes(conn, "svodka-ot-agenta", OLD, surface="mcp")
    conn.commit()
    conn.close()
    out = _cli(db, "write", "--slug", "svodka-ot-agenta", "--kind", "feedback",
               "--title", "Сводка продаж: суммы в долларах", "--reason", "fix",
               "--body", "В сводке продаж суммы писать в долларах США.")
    assert "the mark was taken off" in out and f"skillmem supersede svodka-ot-agenta {OLD}" in out
    conn = _conn(db)
    assert S.get(conn, "svodka-ot-agenta").trusted_at is not None
    assert S.get(conn, "svodka-ot-agenta").supersedes_id is None and S.superseded(conn) == {}
    conn.close()
    assert f"[{OLD}]" in _cli(db, "inject")


def test_a_terminal_write_keeps_the_mark_of_the_owners_own_record(db, at_terminal):
    _replace(db)
    out = _cli(db, "write", "--slug", NEW, "--kind", "feedback", "--reason", "короче",
               "--title", "Сводка продаж: в рублях", "--body", "В рублях целиком.")
    assert "taken off" not in out
    conn = _conn(db)
    assert S.superseded(conn) == {OLD: NEW}
    conn.close()


def test_a_mark_on_a_deleted_record_is_shown_before_approval(db, at_terminal, tmp_path):
    """Approved unseen, it would take that record out the moment a restore
    brought it back."""
    _unapproved(db)
    conn = _conn(db)
    S.set_supersedes(conn, "svodka-ot-agenta", "skill-svodka-staraya")
    S.soft_delete(conn, "skill-svodka-staraya", "test")
    conn.commit()
    conn.close()
    result = CliRunner().invoke(cli_main, ["--db", str(db), "trust", "svodka-ot-agenta"],
                                input="n\n", catch_exceptions=False)
    assert "REPLACES (deleted): skill-svodka-staraya" in result.output
    shown, _ = _stop_and_reply(db, tmp_path)
    assert "replaces (удалено / deleted): skill-svodka-staraya" in json.loads(shown)["systemMessage"]


def test_the_offer_in_chat_leaves_out_a_proposal_that_is_already_replaced(db, tmp_path):
    _unapproved(db)
    _replace(db, NEW, "svodka-ot-agenta")
    transcript = tmp_path / "t.jsonl"
    transcript.write_text('{"timestamp": "2020-01-01T00:00:00Z"}\n', encoding="utf-8")
    out = _hook(db, "pending-rules", {"session_id": "s-gone", "transcript_path": str(transcript)})
    assert "долларах" not in out


def test_mem_update_says_unapproved_only_of_an_unapproved_record(db, mcp):
    _replace(db)                                    # OLD is replaced by NEW already
    _unapproved(db)
    body = "В сводке продаж суммы писать в долларах."
    out = _payload(mcp._tool_update({"slug": "svodka-ot-agenta", "body": body, "reason": "r",
                                     "supersedes": OLD}))
    assert "not approved" in out["note"]
    conn = _conn(db)
    owner_trusts(conn, "svodka-ot-agenta", trusted=True,
                 expect_supersedes=S.get(conn, "svodka-ot-agenta").supersedes_id)
    conn.commit()
    conn.close()


@pytest.mark.parametrize("second", [None, "skill-svodka-novaya"])
def test_a_dump_that_turns_a_pair_around_restores_whatever_the_order(db, tmp_path, at_terminal,
                                                                     second):
    """In the database OLD replaces NEW; the dump says NEW replaces OLD, and
    OLD replaces nothing or a third record. Set one file at a time, the first
    mark met the one not yet rewritten and was refused as a circle."""
    _replace(db)
    if second:
        _replace(db, OLD, second)
    _cli(db, "export-all", str(tmp_path / "dump"))
    _replace(db, NEW, None)
    _replace(db, OLD, None)
    _replace(db, OLD, NEW)                           # the other way round
    out = _cli(db, "import-vault", str(tmp_path / "dump"))
    assert "failed=0" in out
    conn = _conn(db)
    assert S.read_record(conn, NEW)["supersedes"] == OLD
    assert S.read_record(conn, OLD)["supersedes"] == second
    conn.close()


def test_a_mark_that_cannot_be_restored_says_the_record_itself_is_in(db, tmp_path, at_terminal):
    _replace(db)
    _cli(db, "export-all", str(tmp_path / "dump"))
    for path in (tmp_path / "dump").rglob("*.md"):
        if f"name: {OLD}\n" in path.read_text(encoding="utf-8"):
            path.unlink()
    out = _cli(tmp_path / "other.db", "import-vault", str(tmp_path / "dump"), ok=None)
    assert "imported, but its `supersedes` was not restored" in out


# --- found in the second review ----------------------------------------------------------


def test_a_seal_put_before_approval_does_not_carry_an_agents_mark_through(db, at_terminal):
    """Two writes at a terminal: the first, without --kind, seals the agent's
    record and does not approve it; the second approves it. The mark was the
    agent's all along."""
    _unapproved(db)
    conn = _conn(db)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(S, "owner_present", lambda: False)
        S.set_supersedes(conn, "svodka-ot-agenta", OLD, surface="mcp")
    conn.commit()
    conn.close()
    title = "Сводка продаж: суммы в долларах"
    _cli(db, "write", "--slug", "svodka-ot-agenta", "--title", title, "--reason", "r",
         "--body", "В сводке продаж суммы писать в долларах США.")
    conn = _conn(db)
    item = S.get(conn, "svodka-ot-agenta")
    assert item.owner_seal == 1 and item.trusted_at is None and item.supersedes_id is not None
    conn.close()
    out = _cli(db, "write", "--slug", "svodka-ot-agenta", "--kind", "feedback", "--title", title,
               "--reason", "r", "--body", "В сводке продаж суммы писать в долларах США. Всегда.")
    assert "the mark was taken off" in out
    conn = _conn(db)
    assert S.get(conn, "svodka-ot-agenta").trusted_at is not None and S.superseded(conn) == {}
    conn.close()


def _agent_pins(db: Path, slug: str = "svodka-ot-agenta") -> None:
    conn = _conn(db)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(S, "owner_present", lambda: False)
        assert S.set_pinned(conn, slug, True, surface="mcp")["changed"]
    conn.commit()
    conn.close()


def test_approving_a_rule_does_not_approve_a_pin_put_before(db, at_terminal):
    """A pinned approved rule is in every briefing. The pin is not shown at
    approval, so an agent's pin on its own proposal does not ride in on it."""
    _unapproved(db)
    _agent_pins(db)
    result = CliRunner().invoke(cli_main, ["--db", str(db), "trust", "svodka-ot-agenta"],
                                input="y\n", catch_exceptions=False)
    assert "the pin was taken off" in result.output
    assert "долларах" not in _cli(db, "inject")
    _cli(db, "pin", "svodka-ot-agenta")                      # the owner's own pin holds
    assert "долларах" in _cli(db, "inject")


def test_review_and_the_offer_in_chat_take_the_pin_off_too(db, at_terminal, tmp_path):
    _unapproved(db)
    _agent_pins(db)
    result = CliRunner().invoke(cli_main, ["--db", str(db), "review"], input="y\n",
                                catch_exceptions=False)
    assert "the pin was taken off" in result.output and "долларах" not in _cli(db, "inject")
    _unapproved(db, "svodka-ot-agenta-2")
    _agent_pins(db, "svodka-ot-agenta-2")
    _, reply = _stop_and_reply(db, tmp_path)
    assert "approved 1: svodka-ot-agenta-2" in reply and "not pinned" in reply
    conn = _conn(db)
    assert not S.get(conn, "svodka-ot-agenta-2").pinned
    conn.close()


def test_a_terminal_write_takes_the_pin_off_as_well(db, at_terminal):
    _unapproved(db)
    _agent_pins(db)
    out = _cli(db, "write", "--slug", "svodka-ot-agenta", "--kind", "feedback", "--reason", "r",
               "--title", "Сводка продаж: суммы в долларах",
               "--body", "В сводке продаж суммы писать в долларах США.")
    assert "the pin was taken off" in out and "долларах" not in _cli(db, "inject")


def test_the_pin_of_an_approved_rule_survives_its_rewrite_and_a_skills_pin_its_approval(
        db, at_terminal):
    _cli(db, "write", "--slug", NEW, "--kind", "feedback", "--reason", "короче",
         "--title", "Сводка продаж: в рублях", "--body", "В рублях целиком.")
    conn = _conn(db)
    assert S.get(conn, NEW).pinned
    S.upsert(conn, S.MemoryItem(slug="skill-agenta", kind="skill", origin="agent",
                                title="Навык", body="шаги"), surface="mcp")
    S.set_pinned(conn, "skill-agenta", True)
    S.set_trust(conn, "skill-agenta", trusted=True)
    assert S.get(conn, "skill-agenta").pinned        # a pinned skill is in no briefing
    conn.close()


def test_a_pinned_rule_replaced_by_one_that_is_not_pinned_is_named(db, at_terminal):
    """Neither is in the briefing then, and the rule that had to hold in every
    task would stop arriving without a word."""
    conn = _conn(db)
    conn.execute("UPDATE memory_items SET pinned = 0 WHERE slug = ?", (NEW,))
    conn.commit()
    conn.close()
    _replace(db)
    out = _cli(db, "inject")
    assert f"[{OLD}]" not in out and f"[{NEW}]" not in out
    line = next(ln for ln in out.splitlines() if "replaced by a rule that is NOT pinned" in ln)
    assert f"{OLD} (now {NEW})" in line and "skillmem pin" in line
    info = json.loads(_cli(db, "doctor"))["briefing"]
    assert info["pinned_replaced_by_unpinned"] == [[OLD, NEW]] and NEW in info["warning"]
    _cli(db, "pin", NEW)
    out = _cli(db, "inject")
    assert f"[{NEW}]" in out and "NOT pinned" not in out
    assert "warning" not in json.loads(_cli(db, "doctor"))["briefing"]


def test_the_offer_in_chat_covers_the_text_it_showed(db, tmp_path, monkeypatch):
    """The listing's hash is read before the text shown: a rewrite in between
    must not leave "approve" covering a version nobody displayed."""
    _unapproved(db)
    real = S.get
    state = {"done": False}

    def rewritten_first(conn, slug):
        if slug == "svodka-ot-agenta" and not state["done"]:
            state["done"] = True
            S.upsert(conn, S.MemoryItem(slug=slug, kind="feedback", origin="agent",
                                        title="Сводка продаж: суммы в долларах",
                                        body="В сводке продаж суммы писать в евро."),
                     surface="mcp", reason="rewrite")
            conn.commit()
        return real(conn, slug)
    monkeypatch.setattr(S, "get", rewritten_first)
    transcript = tmp_path / "t.jsonl"
    transcript.write_text('{"timestamp": "2020-01-01T00:00:00Z"}\n', encoding="utf-8")
    shown = _hook(db, "pending-rules", {"session_id": "s-ver", "transcript_path": str(transcript)})
    monkeypatch.setattr(S, "get", real)
    assert "в евро" in json.loads(shown)["systemMessage"]
    from skillmem import hooks as H
    conn = _conn(db)
    assert H._read_pending("s-ver")["pending"] == [
        ["svodka-ot-agenta", S.get(conn, "svodka-ot-agenta").content_hash, None]]
    conn.close()


def test_a_text_that_grows_past_the_offer_when_shown_goes_to_review(db, tmp_path):
    """Escapes make control characters four times their length: three such
    rules were 18,000 characters shown, a preview to the owner, and all three
    on the ledger for "approve"."""
    conn = _conn(db)
    S.upsert(conn, S.MemoryItem(slug="upravlyayushchie", kind="feedback", origin="agent",
                                title="Правило", body="\x01" * 1400))
    S.upsert(conn, S.MemoryItem(slug="dlinnyy-zagolovok", kind="feedback", origin="agent",
                                title="\x01" * 100, body="коротко"))
    conn.commit()
    conn.close()
    transcript = tmp_path / "t.jsonl"
    transcript.write_text('{"timestamp": "2020-01-01T00:00:00Z"}\n', encoding="utf-8")
    out = _hook(db, "pending-rules", {"session_id": "s-long", "transcript_path": str(transcript)})
    assert len(out) < 2000 and "skillmem review" in out
    from skillmem import hooks as H
    assert H._read_pending("s-long")["pending"] == []


def test_a_replaced_record_is_still_found_by_meaning_among_many_weak_neighbours(
        memhome, monkeypatch):
    """The floor on the cosine is asked before the pool is cut: fifty records
    under it, put ahead of the one replaced record that matched, filled the
    pool, were dropped, and the search came back empty."""
    np = pytest.importorskip("numpy")   # the semantic extra
    from skillmem import embed

    def fake(text):
        vec = np.array([1.0, 0.0] if "сводк" in (text or "").lower() else [0.1, 0.995],
                       dtype="float32")
        return (vec / np.linalg.norm(vec)).tobytes()
    monkeypatch.delenv("MEM_SEMANTIC", raising=False)
    monkeypatch.setattr(embed, "embed_text", fake)
    monkeypatch.setattr(embed, "pack_query", fake)
    conn = S.connect(memhome / "memory.db")
    S.init_schema(conn)
    with as_owner():
        for i in range(55):
            S.upsert(conn, S.MemoryItem(slug=f"other-{i:02d}", kind="feedback", origin="owner",
                                        title=f"другое {i}", body="совсем о другом"))
        S.upsert(conn, S.MemoryItem(slug="old", kind="feedback", origin="owner",
                                    title="Сводка", body="формат сводки"))
        S.upsert(conn, S.MemoryItem(slug="new", kind="note", origin="owner",
                                    title="замена", body="совсем о другом тоже"))
        S.set_trust(conn, "new", trusted=True)
        S.set_supersedes(conn, "new", "old")
        conn.commit()
    # no word of the query is in any record: the vector alone finds it
    assert S._bm25_ids(conn, "сводкообразное", kind="feedback") == []
    hits = S.search(conn, "сводкообразное", kind="feedback", limit=3)
    assert [(h["slug"], h.get("superseded_by")) for h in hits] == [("old", "new")]
    conn.close()


def test_a_skill_replaced_while_recall_was_reading_says_so(db, monkeypatch):
    """The marks are read after the rows: read before, a mark approved in
    between gave a row with no `superseded_by`, which a hook then showed."""
    real = S._fetch_live

    def approved_meanwhile(conn, ids, visible=None, **kw):
        rows = real(conn, ids, visible, **kw)
        with as_owner():
            S.set_supersedes(conn, "skill-svodka-novaya", "skill-svodka-staraya")
        conn.commit()
        return rows
    conn = _conn(db)
    monkeypatch.setattr(S, "_fetch_live", approved_meanwhile)
    found = S.recall_skills(conn, "сводка продаж", auto_reinforce=False)
    monkeypatch.setattr(S, "_fetch_live", real)
    assert {r["slug"]: r.get("superseded_by") for r in found}["skill-svodka-staraya"] \
        == "skill-svodka-novaya"
    conn.close()


def test_a_mark_that_cannot_be_restored_leaves_the_one_the_record_had(db, tmp_path, at_terminal):
    _replace(db)
    _cli(db, "export-all", str(tmp_path / "dump"))
    for path in (tmp_path / "dump").rglob("*.md"):
        text = path.read_text(encoding="utf-8")
        if f"name: {NEW}\n" in text:
            path.write_text(text.replace(f"supersedes: {OLD}", "supersedes: no-such-record"),
                            encoding="utf-8")
    out = _cli(db, "import-vault", str(tmp_path / "dump"), ok=None)
    assert "was not restored" in out
    conn = _conn(db)
    assert S.read_record(conn, NEW)["supersedes"] == OLD
    conn.close()


def test_a_dump_that_says_null_clears_a_mark_on_a_deleted_record(db, tmp_path, at_terminal):
    """Or the mark would sit unseen and take the record out when it came back."""
    _cli(db, "export-all", str(tmp_path / "dump"))              # `supersedes: null`
    _replace(db, NEW, "skill-svodka-staraya")
    conn = _conn(db)
    S.soft_delete(conn, "skill-svodka-staraya", "test")
    conn.commit()
    conn.close()
    for path in (tmp_path / "dump").rglob("*.md"):
        if "name: skill-svodka-staraya\n" in path.read_text(encoding="utf-8"):
            path.unlink()                                       # do not revive it here
    _cli(db, "import-vault", str(tmp_path / "dump"))
    conn = _conn(db)
    assert S.get(conn, NEW).supersedes_id is None
    conn.close()


def test_doctor_survives_a_briefing_that_cannot_be_made(db, monkeypatch):
    def broken(*a, **kw):
        raise RuntimeError("no")
    monkeypatch.setattr(S, "briefing", broken)
    info = json.loads(_cli(db, "doctor"))
    assert "RuntimeError" in info["briefing"]["error"] and "schema_version" in info
