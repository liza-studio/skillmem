"""auto-recall shows a record only when it is close enough to the prompt.

In two series of 24 tasks the hook gave exactly five records in 126 runs of
144, whatever was found: the ranking has an order and no measure of how good
its first place is. A record is shown when the cosine of the prompt and the
record reaches SKILLMEM_AUTO_RECALL_MIN_COSINE, or when it holds
SKILLMEM_AUTO_RECALL_MIN_WORDS of the prompt's words (jargon, which the
embedding model does not see); with no embedding model the hook works as it did.

The embedder here is a stand-in with three directions (sales, contracts,
weather), so a cosine is known exactly. Cyrillic fixtures are intentional.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

np = pytest.importorskip("numpy")       # the semantic extra: its own CI job has it

from skillmem import embed, storage as S
from skillmem.cli import main as cli_main
from tests import owner_trusts

AXES = ("сводк", "договор", "погод")


def _fake_embed(text: str) -> bytes | None:
    if not embed.semantic_enabled():       # as the model's loader answers
        return None
    low = (text or "").lower()
    vec = np.array([float(axis in low) for axis in AXES] + [0.0], dtype="float32")
    if not vec.any():
        vec[3] = 1.0                       # about nothing we know: its own direction
    return (vec / np.linalg.norm(vec)).tobytes()


@pytest.fixture
def db(memhome: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.setenv("SKILLMEM_HOOK_LOG", str(tmp_path / "hooks.log"))
    monkeypatch.delenv("SKILLMEM_AUTO_RECALL_MIN_COSINE", raising=False)
    monkeypatch.delenv("SKILLMEM_AUTO_RECALL_MIN_WORDS", raising=False)
    monkeypatch.delenv("MEM_SEMANTIC", raising=False)
    monkeypatch.setattr(embed, "embed_text", _fake_embed)
    monkeypatch.setattr(embed, "pack_query", _fake_embed)
    path = memhome / "memory.db"
    conn = S.connect(path)
    S.init_schema(conn)
    for slug, kind, title, body, approve in (
        # cosine to the prompt about a «сводка»: 1.0, 0.707, 0.0; every one holds the
        # word «продаж», one of the prompt's seven
        ("svodka-format", "feedback", "Сводка продаж: три строки", "Суммы продаж в рублях.", True),
        ("svodka-i-dogovor", "feedback", "Сводка продаж по договорам", "Продаж по договору.", True),
        ("dogovor-proverka", "feedback", "Договор: что проверять", "До продаж проверить.", True),
        ("skill-pogoda", "skill", "Погода и план продаж", "Продаж меньше в дождь.", True),
        ("svodka-chuzhaya", "feedback", "Сводка продаж в долларах", "Продаж в долларах.", False),
        ("dogovor-chuzhoy", "feedback", "Договор без проверки", "Продаж без проверки.", False),
    ):
        S.upsert(conn, S.MemoryItem(slug=slug, kind=kind, title=title, body=body,
                                    origin="owner" if approve else "agent"))
        if approve:
            owner_trusts(conn, slug, trusted=True)
    assert conn.execute("SELECT COUNT(*) FROM memory_items WHERE embedding IS NULL"
                        ).fetchone()[0] == 0
    conn.close()
    return path


PROMPT = "сделай сводку продаж за вчера по всем магазинам сети"


def _auto_recall(db: Path, prompt: str = PROMPT) -> str:
    result = CliRunner().invoke(
        cli_main, ["--db", str(db), "hook", "auto-recall"],
        input=json.dumps({"prompt": prompt, "session_id": "s-threshold"}, ensure_ascii=False),
        catch_exceptions=False)
    assert result.exit_code == 0, result.output
    if not result.output.strip():
        return ""
    return json.loads(result.output)["hookSpecificOutput"]["additionalContext"]


def _event(tmp_path: Path) -> dict:
    lines = (tmp_path / "hooks.log").read_text(encoding="utf-8").splitlines()
    return json.loads(lines[-1])


def test_a_record_far_from_the_prompt_is_not_shown(db):
    context = _auto_recall(db)
    assert "[svodka-format]" in context and "[svodka-i-dogovor]" in context
    assert "[dogovor-proverka]" not in context and "[skill-pogoda]" not in context


def test_the_same_holds_inside_the_untrusted_frame(db):
    context = _auto_recall(db)
    assert "[svodka-chuzhaya]" in context and "[dogovor-chuzhoy]" not in context


def test_a_prompt_close_to_nothing_gets_nothing(db, tmp_path):
    """Words in common, and nothing more: five records used to arrive."""
    assert _auto_recall(db, "расскажи про историю продаж в Древнем Риме и в Греции") == ""
    event = _event(tmp_path)
    assert event["status"] == "empty" and event["n"] == 0
    assert event["min_cosine"] == 0.51 and event["min_words"] == 0.2 and event["weak"] >= 3


def test_a_record_that_holds_enough_of_the_prompts_words_is_shown(db):
    """The model does not see jargon: by cosine this record is as far as can be."""
    context = _auto_recall(db, "что именно нужно проверять заранее до продаж")
    assert "[dogovor-proverka]" in context           # cosine 0, three words of six
    assert "[svodka-format]" not in context          # cosine 0, one word of six


def test_the_share_of_words_is_an_environment_variable(db, monkeypatch):
    assert "[dogovor-proverka]" not in _auto_recall(db)          # 1 word of 7
    monkeypatch.setenv("SKILLMEM_AUTO_RECALL_MIN_WORDS", "0.1")
    assert "[dogovor-proverka]" in _auto_recall(db)


def test_a_share_of_one_leaves_the_cosine_to_decide(db, monkeypatch):
    monkeypatch.setenv("SKILLMEM_AUTO_RECALL_MIN_WORDS", "1")
    context = _auto_recall(db, "что проверять до продаж: сводка, договор, погода")
    assert "[svodka-i-dogovor]" in context


def test_the_threshold_is_an_environment_variable(db, monkeypatch):
    monkeypatch.setenv("SKILLMEM_AUTO_RECALL_MIN_COSINE", "0.9")
    monkeypatch.setenv("SKILLMEM_AUTO_RECALL_MIN_WORDS", "1")     # the cosine alone
    context = _auto_recall(db)
    assert "[svodka-format]" in context and "[svodka-i-dogovor]" not in context


@pytest.mark.parametrize("name", ["SKILLMEM_AUTO_RECALL_MIN_COSINE",
                                  "SKILLMEM_AUTO_RECALL_MIN_WORDS"])
def test_zero_switches_the_threshold_off(db, monkeypatch, tmp_path, name):
    monkeypatch.setenv(name, "0")
    context = _auto_recall(db)
    assert "[dogovor-proverka]" in context and "[skill-pogoda]" in context
    assert "min_cosine" not in _event(tmp_path)


@pytest.mark.parametrize("value", ["", "abc", "-1", "1.5", "nan"])
def test_a_value_that_is_not_a_share_leaves_the_default(db, monkeypatch, value, tmp_path):
    monkeypatch.setenv("SKILLMEM_AUTO_RECALL_MIN_COSINE", value)
    assert "[dogovor-proverka]" not in _auto_recall(db)
    assert _event(tmp_path)["min_cosine"] == 0.51


def test_without_an_embedding_model_the_hook_works_as_before(db, monkeypatch, tmp_path):
    monkeypatch.setattr(embed, "embed_text", lambda text: None)
    monkeypatch.setattr(embed, "pack_query", lambda text: None)
    context = _auto_recall(db)
    assert "[dogovor-proverka]" in context and "[skill-pogoda]" in context
    assert _event(tmp_path)["relevance"] == "off:no-embedding"


def test_semantic_switched_off_is_no_embedding_model(db, monkeypatch, tmp_path):
    monkeypatch.setenv("MEM_SEMANTIC", "0")
    assert "[dogovor-proverka]" in _auto_recall(db)
    assert _event(tmp_path)["relevance"] == "off:no-embedding"


def test_a_record_without_an_embedding_is_not_judged(db):
    """Written while the model was away: it has no cosine, and silence about
    a rule is worse than one line too many (`reindex-embeddings` fills it)."""
    conn = S.connect(db)
    conn.execute("UPDATE memory_items SET embedding = NULL WHERE slug = 'dogovor-proverka'")
    conn.commit()
    conn.close()
    context = _auto_recall(db)
    assert "[dogovor-proverka]" in context and "[skill-pogoda]" not in context


def test_an_embedding_of_another_width_is_not_judged(db):
    conn = S.connect(db)
    conn.execute("UPDATE memory_items SET embedding = ? WHERE slug = 'dogovor-proverka'",
                 (np.ones(7, dtype="float32").tobytes(),))
    conn.commit()
    conn.close()
    assert "[dogovor-proverka]" in _auto_recall(db)


def test_the_event_says_how_close_the_closest_was(db, tmp_path):
    _auto_recall(db)
    event = _event(tmp_path)
    assert event["best"] == 1.0 and event["min_cosine"] == 0.51
    assert event["weak"] == 3 and event["n"] == 3


def test_a_weak_record_is_not_marked_as_shown(db):
    """What was left out was not shown: neither ledger of the session has it,
    so tool-recall may still offer it and its count of showings is not spent."""
    from skillmem import hooks as H
    _auto_recall(db)
    assert "svodka-format" in H._read_seen("s-threshold")
    assert "dogovor-proverka" not in H._read_seen("s-threshold")
    assert "dogovor-proverka" not in H._shown_counts("s-threshold")
    assert "skill-pogoda" not in H._shown_counts("s-threshold")


def test_tool_recall_is_not_touched(db, monkeypatch):
    """Its own test of relevance is the words of the call (TOOL_RECALL_MIN_MATCH)."""
    result = CliRunner().invoke(
        cli_main, ["--db", str(db), "hook", "tool-recall"],
        input=json.dumps({"tool_name": "Bash", "session_id": "s-tool",
                          "tool_input": {"command": "договор проверять продаж"}},
                         ensure_ascii=False), catch_exceptions=False)
    assert "[dogovor-proverka]" in result.output


def test_closeness_gives_both_measures_and_the_text_they_were_made_of(db):
    conn = S.connect(db)
    near = S.closeness(conn, "сводка: проверить договоры, договор и до продажи!",
                       ["dogovor-proverka", "svodka-format", "svodka-i-dogovor", "no-such"])
    assert set(near) == {"dogovor-proverka", "svodka-format", "svodka-i-dogovor"}
    # the prompt points along «сводка» and «договор» both
    assert near["svodka-i-dogovor"]["cosine"] == pytest.approx(1.0)
    assert near["svodka-format"]["cosine"] == pytest.approx(0.7071, abs=1e-3)
    # distinct stems of three letters and more: сводк, провер, договор, продаж
    assert near["dogovor-proverka"]["words"] == pytest.approx(3 / 4)
    assert near["svodka-format"]["words"] == pytest.approx(2 / 4)
    assert near["svodka-format"]["content_hash"] == S.get(conn, "svodka-format").content_hash
    assert S.closeness(conn, "сводка", []) == {}
    assert S.closeness(conn, "до и на", ["svodka-format"])["svodka-format"]["words"] == 0.0
    conn.execute("UPDATE memory_items SET embedding = NULL WHERE slug = 'svodka-format'")
    conn.commit()
    assert S.closeness(conn, "сводка", ["svodka-format"])["svodka-format"]["cosine"] is None
    conn.close()


def test_closeness_is_none_without_a_model_and_inside_a_transaction(db, monkeypatch):
    conn = S.connect(db)
    with S.tx(conn):
        assert S.closeness(conn, "сводка", ["svodka-format"]) is None
    monkeypatch.setenv("MEM_SEMANTIC", "0")
    assert S.closeness(conn, "сводка", ["svodka-format"]) is None
    conn.close()


def test_a_record_rewritten_since_the_search_read_it_is_not_judged(db, monkeypatch):
    """The measure is of the text in the database now; the row the hook holds
    is the one the search read. When they differ, the record is shown."""
    real = S.closeness

    def later(conn, query, slugs):
        near = real(conn, query, slugs)
        near["dogovor-proverka"]["content_hash"] = "another-text"
        return near
    monkeypatch.setattr(S, "closeness", later)
    context = _auto_recall(db)
    assert "[dogovor-proverka]" in context and "[skill-pogoda]" not in context


def test_a_failed_measure_shows_the_records(db, monkeypatch, tmp_path):
    def broken(*a, **kw):
        raise RuntimeError("no")
    monkeypatch.setattr(S, "closeness", broken)
    assert "[dogovor-proverka]" in _auto_recall(db)
    event = _event(tmp_path)
    assert event["search_errors"] == 1 and event["relevance"] == "off:no-embedding"


# --- the price, with the real model ------------------------------------------


def test_what_the_threshold_costs_on_jargon(memhome, monkeypatch, tmp_path):
    """Written down, not wished for. The model puts "как задеплоить хотфикс и
    рестартовать бота" at 0.1 from both records; the rule is shown for the two
    words it shares with the prompt, and the skill, which shares one (the
    stemmer does not join «рестартовать» and «рестарт»), is not. Both arrive
    with the threshold off."""
    monkeypatch.setenv("SKILLMEM_HOOK_LOG", str(tmp_path / "hooks.log"))
    monkeypatch.delenv("SKILLMEM_AUTO_RECALL_MIN_COSINE", raising=False)
    monkeypatch.delenv("SKILLMEM_AUTO_RECALL_MIN_WORDS", raising=False)
    # the loader's answer is cached for the process, MEM_SEMANTIC=0 included
    monkeypatch.delenv("MEM_SEMANTIC", raising=False)
    embed._model.cache_clear()
    if not embed.available():
        pytest.skip("embedder unavailable (fastembed/model)")
    path = memhome / "memory.db"
    conn = S.connect(path)
    S.init_schema(conn)
    for slug, kind, title, body in (
        ("feedback-deploy-rules", "feedback", "Деплой только через deploy_gated.sh",
         "Никаких хотфиксов напрямую на прод. Только гейт."),
        ("skill-restart-bot", "skill", "Рестарт бота без потери ответов",
         "Только scripts/restart_bot.sh — дренаж in-flight."),
    ):
        S.upsert(conn, S.MemoryItem(slug=slug, kind=kind, title=title, body=body, origin="owner"))
        owner_trusts(conn, slug, trusted=True)
    conn.close()
    prompt = "как правильно задеплоить хотфикс и рестартовать бота на проде"
    context = _auto_recall(path, prompt)
    assert "[feedback-deploy-rules]" in context and "[skill-restart-bot]" not in context
    assert _event(tmp_path)["best"] < 0.3
    monkeypatch.setenv("SKILLMEM_AUTO_RECALL_MIN_COSINE", "0")
    assert "[skill-restart-bot]" in _auto_recall(path, prompt)
