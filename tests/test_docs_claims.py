"""README and CHANGELOG say what the code does, no more.

Behaviour tests pin what the text relies on (what `verify` notices and does
not, what the recap sends and when, what the benchmark script reports); text
tests check that the README still says so in the place a reader meets the
claim. They look for the fact (a name, a number, a commit), not for prose.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from skillmem import storage as S
from skillmem.cli import main as cli_main

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
CHANGELOG = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")


def _section(heading: str, text: str = README) -> str:
    """The text under a `## `/`### ` heading, up to the next heading of the
    same or a higher level."""
    level = heading.split(" ", 1)[0]
    assert f"\n{heading}\n" in text, f"no section {heading!r}"
    rest = text.split(f"\n{heading}\n", 1)[1]
    stop = re.search(rf"^#{{1,{len(level)}}} ", rest, flags=re.M)
    return rest[:stop.start()] if stop else rest


def _flat(text: str) -> str:
    """Prose as one line: a sentence is the same sentence however it wraps."""
    return " ".join(text.split())


def _intro() -> str:
    """Everything a reader sees before the install instructions."""
    return README.split("\n## Quickstart\n", 1)[0]


def _unreleased() -> str:
    """The section these claims went out in: they were unreleased until 0.13.1."""
    return CHANGELOG.split("\n## 0.13.1\n", 1)[1].split("\n## ", 1)[0]


# --------------------------------------------------------------------------- #
# verify: a check that the surviving history hangs together
# --------------------------------------------------------------------------- #


def _history(conn, edits: int = 5) -> None:
    for i in range(edits + 1):
        S.upsert(conn, S.MemoryItem(slug="x", kind="note", title=f"v{i}", body=f"body {i}"),
                 reason=f"r{i}" if i else None)
    assert S.verify_history(conn) == (edits, [])


def test_verify_notices_an_edited_row(conn):
    _history(conn)
    conn.execute("UPDATE memory_history SET old_body = 'FORGED' WHERE id = 2")
    assert S.verify_history(conn)[1]


@pytest.mark.parametrize("row", [1, 3])
def test_verify_notices_a_row_removed_from_the_start_or_the_middle(conn, row):
    _history(conn)
    conn.execute("DELETE FROM memory_history WHERE id = ?", (row,))
    assert S.verify_history(conn)[1]


def test_verify_does_not_notice_the_newest_rows_cut_off(conn):
    """The limit the README has to state: the last hash is kept nowhere else."""
    _history(conn)
    conn.execute("DELETE FROM memory_history WHERE id >= 4")
    assert S.verify_history(conn) == (3, [])
    # and the next edit chains onto the shortened history as if nothing happened
    S.upsert(conn, S.MemoryItem(slug="x", kind="note", title="after", body="after the cut"),
             reason="next")
    assert S.verify_history(conn) == (4, [])


def test_verify_does_not_notice_the_whole_history_deleted(conn):
    _history(conn)
    conn.execute("DELETE FROM memory_history")
    assert S.verify_history(conn) == (0, [])


def test_verify_does_not_notice_a_chain_rewritten_with_new_hashes(conn):
    """No key: whoever can write the database can recompute every hash."""
    _history(conn)
    conn.execute("UPDATE memory_history SET old_body = 'FORGED' WHERE id = 2")
    S._backfill_history_chain(conn)
    assert S.verify_history(conn) == (5, [])


def test_verify_does_not_notice_current_text_changed_in_place(conn):
    """The chain holds replaced versions; the live row is not in it."""
    _history(conn)
    conn.execute("UPDATE memory_items SET body = 'FORGED' WHERE slug = 'x'")
    assert S.verify_history(conn) == (5, [])
    assert S.mismatched_bodies(conn) == []


def test_verify_cli_says_ok_after_the_newest_rows_are_cut_off(memhome):
    db = memhome / "memory.db"
    c = S.connect(db)
    S.init_schema(c)
    _history(c)
    c.execute("DELETE FROM memory_history WHERE id >= 4")
    c.commit()
    c.close()
    result = CliRunner().invoke(cli_main, ["--db", str(db), "verify", "--strict"])
    assert result.exit_code == 0 and "OK" in result.output
    assert "chain intact" not in result.output     # it cannot know that


def test_verify_does_not_notice_rows_forged_onto_the_end(conn):
    _history(conn)
    last = conn.execute("SELECT * FROM memory_history ORDER BY changed_at DESC, id DESC "
                        "LIMIT 1").fetchone()
    entry = {"slug": "x", "old_title": "never was", "old_body": "FORGED",
             "changed_at": last["changed_at"] + 1, "changed_by": "owner", "reason": "forged"}
    conn.execute(
        "INSERT INTO memory_history (slug, old_title, old_body, changed_at, changed_by,"
        " reason, prev_hash, self_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (*entry.values(), last["self_hash"], S._chain_hash(last["self_hash"], entry)))
    assert S.verify_history(conn) == (6, [])


@pytest.mark.parametrize("damage", ["changed", "missing"])
def test_verify_strict_reports_a_body_file_that_no_longer_matches(memhome, damage):
    db = memhome / "memory.db"
    c = S.connect(db)
    S.init_schema(c)
    saved = S.upsert(c, S.MemoryItem(slug="big", kind="note", title="big", body="aaaa " * 3000))
    assert saved.body_path
    c.close()
    path = S.docs_dir() / saved.body_path
    path.write_text("not the approved text", encoding="utf-8") if damage == "changed" \
        else path.unlink()
    result = CliRunner().invoke(cli_main, ["--db", str(db), "verify", "--strict"])
    assert result.exit_code == 1 and "BODY MISMATCH" in result.output
    assert CliRunner().invoke(cli_main, ["--db", str(db), "verify"]).exit_code == 0


def test_verify_reports_a_changed_title_of_a_record_whose_body_is_in_a_file(memhome):
    """The body check hashes title and file together: "current text changed in
    place passes" is true of a body kept in the database only."""
    c = S.connect(memhome / "memory.db")
    S.init_schema(c)
    S.upsert(c, S.MemoryItem(slug="big", kind="note", title="big", body="aaaa " * 3000))
    S.upsert(c, S.MemoryItem(slug="small", kind="note", title="small", body="short"))
    c.execute("UPDATE memory_items SET title = 'FORGED' WHERE slug = 'small'")
    assert S.mismatched_bodies(c) == []
    c.execute("UPDATE memory_items SET title = 'FORGED' WHERE slug = 'big'")
    assert S.mismatched_bodies(c) == ["big"]


def test_readme_does_not_promise_that_verify_catches_everything():
    low = _flat(README).lower()
    assert "detects any after-the-fact tampering" not in low
    assert "**tamper-evident history**" not in low


def test_readme_says_what_verify_checks_and_what_it_misses():
    intro = _intro()
    assert "`skillmem verify`" in intro
    assert "[What `verify` checks](#what-verify-checks)" in intro
    part = _section("### What `verify` checks")
    ok = [line for line in part.splitlines() if line.startswith("|") and "OK" in line]
    for words in ("cut off the end", "whole history deleted", "forged", "recomputed",
                  "in place"):
        assert any(words in line for line in ok), words
    flat = _flat(part)
    assert "no key" in flat and "outside the database" in flat


def test_verify_help_does_not_promise_more_than_the_check(memhome):
    out = _flat(CliRunner().invoke(cli_main, ["verify", "--help"]).output)
    assert "tamper" not in out.lower()
    assert "still in the database" in out
    assert "chain break or body mismatch" in out      # what --strict exits non-zero on


# --------------------------------------------------------------------------- #
# "no cloud": true of storing and searching, not of the session recap
# --------------------------------------------------------------------------- #


def _text_turn(i: int) -> str:
    return json.dumps({"type": "user", "message": {"content": [
        {"type": "text", "text": f"the owner's words, line {i}, marker-7f3a"}]}})


def _transcript(tmp_path: Path, lines: list[str] | None = None) -> Path:
    proj = tmp_path / "projects" / "-Users-someone"
    proj.mkdir(parents=True)
    transcript = proj / "sess.jsonl"
    transcript.write_text(
        "\n".join(lines if lines is not None else [_text_turn(i) for i in range(25)]) + "\n",
        encoding="utf-8")
    return transcript


def _fake_claude(memhome: Path, tmp_path: Path, monkeypatch) -> tuple[Path, list[dict]]:
    from skillmem import hooks as H
    db = memhome / "memory.db"
    S.init_schema(S.connect(db))
    monkeypatch.setenv("SKILLMEM_HOOK_LOG", str(tmp_path / "hooks.log"))
    for name in ("SKILLMEM_NO_RECAP", "SKILLMEM_RECAP_CHILD", "SKILLMEM_RECAP_FORCE"):
        monkeypatch.delenv(name, raising=False)       # the suite may run inside a recap child
    calls: list[dict] = []

    def fake_run(argv, **kw):
        calls.append({"argv": list(argv), "input": kw.get("input", b"").decode("utf-8")})
        return SimpleNamespace(stdout=("## Summary\n" + "x" * 150).encode(), returncode=0,
                               stderr=b"")

    monkeypatch.setattr(H.shutil, "which", lambda *_: "/fake/claude")
    monkeypatch.setattr(H, "_run_child", fake_run)
    return db, calls


def _run_recap_hook(memhome: Path, tmp_path: Path, monkeypatch, env: dict, *,
                    lines: list[str] | None = None, event: str = "Stop") -> list[dict]:
    db, calls = _fake_claude(memhome, tmp_path, monkeypatch)
    result = CliRunner().invoke(
        cli_main, ["--db", str(db), "hook", "session-recap"],
        input=json.dumps({"session_id": "abcd1234-ffff-0000-1111-222233334444",
                          "hook_event_name": event,
                          "transcript_path": str(_transcript(tmp_path, lines))}),
        env=env, catch_exceptions=False)
    assert result.exit_code == 0, result.output
    return calls


def test_the_recap_hands_transcript_text_to_the_model(memhome, tmp_path, monkeypatch):
    from skillmem import hooks as H
    calls = _run_recap_hook(memhome, tmp_path, monkeypatch, {})
    assert len(calls) == 1
    assert calls[0]["argv"][:4] == ["/fake/claude", "-p", "--model", H.RECAP_MODEL]
    assert "the owner's words, line 24, marker-7f3a" in calls[0]["input"]


def test_no_recap_switch_keeps_the_transcript_at_home(memhome, tmp_path, monkeypatch):
    assert _run_recap_hook(memhome, tmp_path, monkeypatch, {"SKILLMEM_NO_RECAP": "1"}) == []


def test_the_switch_does_not_cover_recap_by_hand(memhome, tmp_path, monkeypatch):
    """`skillmem recap` sends too, and SKILLMEM_NO_RECAP is the hook's switch only."""
    db, calls = _fake_claude(memhome, tmp_path, monkeypatch)
    result = CliRunner().invoke(
        cli_main, ["--db", str(db), "recap", str(_transcript(tmp_path))],
        env={"SKILLMEM_NO_RECAP": "1"}, catch_exceptions=False)
    assert result.exit_code == 0, result.output
    assert len(calls) == 1 and "marker-7f3a" in calls[0]["input"]


def _two_stops(memhome, tmp_path, monkeypatch) -> list[dict]:
    db, calls = _fake_claude(memhome, tmp_path, monkeypatch)
    payload = json.dumps({"session_id": "abcd1234-ffff-0000-1111-222233334444",
                          "hook_event_name": "Stop",
                          "transcript_path": str(_transcript(tmp_path))})
    for _ in range(2):
        result = CliRunner().invoke(cli_main, ["--db", str(db), "hook", "session-recap"],
                                    input=payload, catch_exceptions=False)
        assert result.exit_code == 0, result.output
    return calls


def test_the_recap_rate_limit_holds_between_two_stops(memhome, tmp_path, monkeypatch):
    assert len(_two_stops(memhome, tmp_path, monkeypatch)) == 1


def test_the_recap_rate_limit_needs_a_writable_stamp(memhome, tmp_path, monkeypatch):
    """The limit is a stamp file; a hook that cannot write it sends every time."""
    from skillmem import hooks as H
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("", encoding="utf-8")
    monkeypatch.setattr(H, "_recap_stamp", lambda session_id: blocker / "x.stamp")
    assert len(_two_stops(memhome, tmp_path, monkeypatch)) == 2


@pytest.mark.parametrize("event", ["Stop", "SessionEnd"])
def test_a_transcript_under_twenty_lines_is_not_sent(memhome, tmp_path, monkeypatch, event):
    lines = [_text_turn(i) for i in range(19)]
    assert _run_recap_hook(memhome, tmp_path, monkeypatch, {}, lines=lines, event=event) == []


@pytest.mark.parametrize("event, cap_name", [("Stop", "RECAP_MAX_TRANSCRIPT"),
                                             ("SessionEnd", "RECAP_MAX_TRANSCRIPT_FINAL")])
def test_what_the_recap_sends_and_leaves_out(memhome, tmp_path, monkeypatch, event, cap_name):
    """Message text only, the last N KB of it: tool calls, tool results and
    thinking stay; a paste inside a message goes with the message."""
    from skillmem import hooks as H
    blocks = [
        {"type": "user", "message": {"content": [
            {"type": "tool_result", "content": "TOOL-RESULT-marker"}]}},
        {"type": "assistant", "message": {"content": [
            {"type": "thinking", "thinking": "THINKING-marker"},
            {"type": "tool_use", "name": "Bash", "input": {"command": "TOOL-CALL-marker"}},
            {"type": "text", "text": "assistant text, ASSISTANT-marker"}]}},
        {"type": "user", "message": {"content": [
            {"type": "text", "text": "pasted into the message: PASTE-marker sk-not-redacted"}]}},
    ]
    filler = [json.dumps({"type": "user", "message": {"content": [
        {"type": "text", "text": f"EARLY-{i} " + "f" * 1000}]}}) for i in range(80)]
    lines = filler + [json.dumps(b) for b in blocks]
    calls = _run_recap_hook(memhome, tmp_path, monkeypatch, {}, lines=lines, event=event)
    assert len(calls) == 1
    sent = calls[0]["input"]
    for marker in ("TOOL-RESULT-marker", "THINKING-marker", "TOOL-CALL-marker"):
        assert marker not in sent
    for marker in ("ASSISTANT-marker", "PASTE-marker sk-not-redacted"):
        assert marker in sent
    assert "EARLY-0 " not in sent                       # only the tail goes
    cap = getattr(H, cap_name)
    assert len(sent.encode("utf-8")) <= len(H.RECAP_PROMPT.encode("utf-8")) + cap + 16


def test_recap_is_part_of_the_default_install():
    hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    assert "session-recap" in json.dumps(hooks["hooks"]["Stop"])
    assert "session-recap" in json.dumps(hooks["hooks"]["SessionEnd"])


def test_readme_no_cloud_claims_carry_the_recap_caveat():
    """Wherever the README says nothing leaves the machine, the same bullet or
    table row names the hook that sends transcript text to a model."""
    product = README.split("\n## Benchmarks\n", 1)[0]   # a benchmark run has no recap in it
    claims = [line for line in product.splitlines()
              if re.search(r"no cloud|no LLM calls|No API key", line)]
    assert len(claims) >= 2, "the claim moved: update this test with it"
    for line in claims:
        assert "session-recap" in line or "session recap" in line, line[:80]
    intro = _intro()
    assert "SKILLMEM_NO_RECAP=1" in intro
    assert "claude -p" in intro
    assert "`skillmem recap`" in intro                 # the command sends too
    help_text = _flat(CliRunner().invoke(cli_main, ["recap", "--help"]).output)
    assert "claude -p" in help_text and "SKILLMEM_NO_RECAP" in help_text
    plugin = (ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
    assert "nothing leaves the machine" not in plugin and "session recap" in plugin


def test_readme_strength_bullet_names_the_unchecked_surfaces():
    bullet = next(line for line in _intro().splitlines() if "Ebbinghaus strength model" in line)
    assert "only on evidence" not in bullet
    assert "CLI" in bullet and "HTTP" in bullet


def test_plugin_listing_counts_the_hook_events_right():
    hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    listing = (ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8")
    assert len(hooks) == 6 and "hooks on six events" in listing


def test_readme_hook_table_says_what_the_recap_sends():
    from skillmem import hooks as H
    rows = [line for line in _section("## Hooks").splitlines()
            if line.startswith("| Stop | `session-recap`")
            or line.startswith("| SessionEnd | `session-recap`")]
    assert len(rows) == 2
    stop, final = rows
    assert f"{H.RECAP_MAX_TRANSCRIPT // 1024} KB" in stop
    assert f"{H.RECAP_MAX_TRANSCRIPT_FINAL // 1024} KB" in final
    assert "SKILLMEM_RECAP_MODEL" in stop and "SKILLMEM_NO_RECAP=1" in stop
    assert "under 20 lines" in stop and "`skillmem recap`" in stop
    assert "does not remove" in stop           # --hooks minimal after a full install
    assert "stamp file" in stop                # what the rate limit rests on
    assert "--settings" in stop                # no hooks in the child only where the CLI can
    if "SKILLMEM_RECAP_MODEL" not in os.environ:      # the default, as the code has it
        assert f"default `{H.RECAP_MODEL}`" in stop


# --------------------------------------------------------------------------- #
# measurements: revision, search mode, denominator, conditions
# --------------------------------------------------------------------------- #

_spec = importlib.util.spec_from_file_location(
    "bench_longmemeval_docs", ROOT / "bench" / "longmemeval.py")
B = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(B)

RECORDS = [
    {"question_id": "q1", "question_type": "single-session-user",
     "question": "what tent did I buy?",
     "haystack_session_ids": ["s1"], "haystack_dates": ["2023/05/01 (Mon) 09:30"],
     "haystack_sessions": [[{"role": "user", "content": "I bought a green tent",
                             "has_answer": True}]]},
    {"question_id": "q2", "question_type": "single-session-user",
     "question": "nothing marks the answer here",
     "haystack_session_ids": ["s2"], "haystack_dates": ["2023/05/02 (Tue) 09:30"],
     "haystack_sessions": [[{"role": "user", "content": "small talk"}]]},
]


THREE_TURNS = {
    "question_id": "q3", "question_type": "multi-session", "question": "what tent did I buy?",
    "haystack_session_ids": ["s3"], "haystack_dates": ["2023/05/03 (Wed) 09:30"],
    "haystack_sessions": [[
        {"role": "user", "content": "I bought a green tent", "has_answer": True},
        {"role": "assistant", "content": "Enjoy the trip"},
        {"role": "user", "content": "and a stove"}]]}


def _bench(tmp_path: Path, monkeypatch, *, embeds=None) -> tuple[dict, list[list[int]]]:
    """Run the script on two questions. ``embeds``: None for no model, else a
    predicate saying which texts the stand-in embedder gives a vector."""
    from skillmem import embed
    monkeypatch.setenv("MEM_SEMANTIC", "0")       # the real model is never loaded here
    embed._model.cache_clear()
    if embeds is not None:
        np = pytest.importorskip("numpy")         # an extra: the base install has none
        vec = np.zeros(embed.DIM, dtype="float32")
        vec[0] = 1.0
        monkeypatch.setattr(embed, "semantic_enabled", lambda: True)
        monkeypatch.setattr(embed, "embed_text",
                            lambda text: vec.tobytes() if embeds(text) else None)
        monkeypatch.setattr(embed, "pack_query", lambda text: vec.tobytes())
    seen: list[list[int]] = []
    real = S._vector_ids
    monkeypatch.setattr(S, "_vector_ids",
                        lambda *a, **kw: (seen.append(real(*a, **kw)), seen[-1])[1])
    data = tmp_path / "oracle.json"
    data.write_text(json.dumps(RECORDS), encoding="utf-8")
    return B.run(data, sample=None, k=5), seen


def test_bench_report_says_bm25_when_no_turn_was_embedded(tmp_path, monkeypatch):
    """Search carries on with BM25 when the model does not load; a number
    published as hybrid has to be able to show that it was."""
    report, seen = _bench(tmp_path, monkeypatch)
    assert report["retrieval"] == "bm25" and report["embedding_model"] is None
    assert (report["turns_stored"], report["turns_embedded"]) == (1, 0)
    assert seen == [[]]                            # the one search had no vector side


def test_bench_report_says_hybrid_when_every_turn_was_embedded(tmp_path, monkeypatch):
    from skillmem import embed
    report, seen = _bench(tmp_path, monkeypatch, embeds=lambda text: True)
    assert report["retrieval"] == "hybrid"
    assert report["embedding_model"] == embed.MODEL_NAME
    assert (report["turns_stored"], report["turns_embedded"]) == (1, 1)
    assert len(seen) == 1 and seen[0]              # the search did get vector candidates
    assert report["overall"] == {"n": 1, "hit@5": 1.0, "mrr": 1.0}


def test_bench_report_says_mixed_when_only_some_turns_were_embedded(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "_load", lambda _path: [THREE_TURNS])
    report, _ = _bench(tmp_path, monkeypatch, embeds=lambda text: "tent" in text)
    assert report["retrieval"] == "mixed"
    assert (report["turns_stored"], report["turns_embedded"]) == (3, 1)


def test_bench_label_ignores_questions_it_never_searched(tmp_path, monkeypatch):
    """q2 is skipped: whether its turn was embedded changes no search."""
    report, _ = _bench(tmp_path, monkeypatch, embeds=lambda text: "tent" in text)
    assert report["retrieval"] == "hybrid"
    assert (report["turns_stored"], report["turns_embedded"]) == (1, 1)


def test_bench_label_with_nothing_evaluated(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "_load", lambda _path: [RECORDS[1]])
    report, seen = _bench(tmp_path, monkeypatch)
    assert report["retrieval"] == "none" and seen == []


def test_bench_report_says_what_its_time_covers_and_its_denominator(tmp_path, monkeypatch):
    report, seen = _bench(tmp_path, monkeypatch)
    assert (report["sampled"], report["evaluated"], report["skipped_no_support"]) == (2, 1, 1)
    assert report["overall"]["n"] == 1
    assert len(seen) == 1                          # the skipped question was stored, not searched
    assert "skipped ones included" in report["seconds_cover"]


def test_bench_stores_turns_as_a_kind_the_recap_weight_never_touches(tmp_path, monkeypatch):
    """Why LongMemEval could not have moved with the 0.13 recap weighting."""
    monkeypatch.setenv("MEM_SEMANTIC", "0")
    conn = S.connect(tmp_path / "b.db")
    S.init_schema(conn)
    B._populate(conn, RECORDS[0])
    kinds = {r["kind"] for r in conn.execute("SELECT kind FROM memory_items")}
    assert kinds == {"document"} and not kinds & set(S._RECAP_KINDS)


_LABELS = ("**Revision**", "**Search mode**", "**Denominator**", "**Conditions**")


def _condition_rows(part: str) -> dict[str, list[str]]:
    rows: dict[str, list[str]] = {}
    for line in part.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells and cells[0] in _LABELS:
            rows[cells[0]] = cells[1:]
    return rows


def test_readme_longmemeval_states_revision_mode_denominator_conditions():
    rows = _condition_rows(_section("### LongMemEval (retrieval)"))
    assert set(rows) == set(_LABELS)
    assert all(len(cells) == 1 and cells[0] for cells in rows.values())
    assert "5dbb70c" in rows["**Revision**"][0] and "0.9.0" in rows["**Revision**"][0]
    assert "not recorded" in rows["**Revision**"][0]    # the commit of the run
    mode = rows["**Search mode**"][0]
    assert "BM25" in mode
    assert all(f"`{v}`" in mode for v in ("retrieval", "hybrid", "bm25", "mixed", "none"))
    assert "479" in rows["**Denominator**"][0]
    assert "skipped_no_support" in rows["**Denominator**"][0]
    assert "storing" in rows["**Conditions**"][0]       # what the 0.76 s covers


def test_readme_agent_level_numbers_state_the_same_four_for_each_of_three():
    part = _section("### Does the agent remember?")
    rows = _condition_rows(part)
    assert set(rows) == set(_LABELS)
    assert all(len(cells) == 3 and all(cells) for cells in rows.values()), rows
    assert all("not recorded" in " ".join(rows[label]).lower()
               for label in ("**Revision**", "**Search mode**", "**Conditions**"))
    low = _flat(part).lower()
    assert "do not compare" in low                # what the control arm does not stand for
    assert "not in this repository" in low        # scenarios, questions, database, results
    assert "bench/ab" in part and "regex" in low  # the harness that IS here is another one


def test_readme_headline_numbers_carry_their_conditions():
    intro = _intro()
    para = _flat(next(p for p in intro.split("\n\n") if "0.871" in p))
    assert "0.9.0" in para and "479" in para and "no run on the current code" in para
    assert "measured, not asserted" not in intro
    para = next(p for p in README.split("\n\n") if "0.889" in p)
    assert "`document`" in para and "denominator" in para
    after = _flat(intro.split("**10 / 10**", 1)[1])
    assert "does not compare" in after


def test_readme_adds_no_comparison_table_with_other_memory_tools():
    """Left for a person to write: not this change's to add."""
    for name in ("claude-mem", "mem0 |", "| Mem0", "| claude-mem"):
        assert name not in README


def test_ab_readme_says_where_its_numbers_come_from():
    text = (ROOT / "bench" / "ab" / "README.md").read_text(encoding="utf-8")
    part = _flat(_section("## Where the numbers in this file come from", text))
    assert "not in this repository" in part and "not recorded" in part


def test_changelog_unreleased_records_the_narrowed_claims():
    part = _flat(_unreleased())
    assert "README says what `verify` checks" in part
    for words in ("session-recap", "`skillmem recap`", "5dbb70c", "`retrieval`"):
        assert words in part, words
