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
    owner_trusts(conn, "svodka-ot-agenta", trusted=True)
    conn.commit()
    assert S.superseded(conn) == {OLD: "svodka-ot-agenta"}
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
    assert OLD not in out and NEW not in out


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
    owner_trusts(conn, NEW, trusted=True)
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
