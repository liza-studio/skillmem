"""A rule a hook shows carries the day it last changed.

In the pilot an old rule ("sums in thousands") was the one auto-recall found,
and nothing on its line said it was the older of two: the hook printed slug,
title and body. The briefing tells the agent that of two rules about the same
thing the later one holds; the date is what makes that usable.

Cyrillic fixtures are intentional, as in test_hooks.py.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import pytest
from click.testing import CliRunner

from skillmem import storage as S
from skillmem.cli import main as cli_main
from tests import owner_trusts

OLD = 1_780_000_000
NEW = OLD + 90 * 86400
PROMPT = "сделай сводку продаж за вчера, суммы и возвраты"


def _day(ts: int) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts))


@pytest.fixture
def db(memhome: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.setenv("SKILLMEM_HOOK_LOG", str(tmp_path / "hooks.log"))
    path = memhome / "memory.db"
    conn = S.connect(path)
    S.init_schema(conn)
    for slug, kind, title, body, ts, approve in (
        ("svodka-v-tysyachah", "feedback", "Сводка продаж: суммы в тысячах",
         "В сводке продаж суммы писать в тысячах рублей.", OLD, True),
        ("svodka-v-rublyah", "feedback", "Сводка продаж: суммы в рублях целиком",
         "В сводке продаж суммы писать в рублях целиком, вместо прежнего формата.", NEW, True),
        ("svodka-chuzhaya", "feedback", "Сводка продаж: суммы в долларах",
         "В сводке продаж суммы писать в долларах.", NEW, False),
        ("skill-svodka", "skill", "Как собрать сводку продаж",
         "Выручка минус возвраты, суммы из кассы.", OLD, True),
    ):
        S.upsert(conn, S.MemoryItem(slug=slug, kind=kind, title=title, body=body,
                                    origin="owner" if approve else "agent"))
        if approve:
            owner_trusts(conn, slug, trusted=True)
        conn.execute("UPDATE memory_items SET updated_at = ?, strength = 0.9 WHERE slug = ?",
                     (ts, slug))
    conn.commit()
    conn.close()
    return path


def _auto_recall(db: Path) -> str:
    result = CliRunner().invoke(
        cli_main, ["--db", str(db), "hook", "auto-recall"],
        input=json.dumps({"prompt": PROMPT, "session_id": "s-dates"}, ensure_ascii=False),
        catch_exceptions=False)
    assert result.exit_code == 0, result.output
    return json.loads(result.output)["hookSpecificOutput"]["additionalContext"]


def test_each_rule_line_says_when_the_rule_last_changed(db):
    context = _auto_recall(db)
    assert f"- [svodka-v-tysyachah] ({_day(OLD)}) Сводка продаж: суммы в тысячах" in context
    assert f"- [svodka-v-rublyah] ({_day(NEW)}) Сводка продаж: суммы в рублях целиком" in context


def test_a_skill_line_is_as_it_was(db):
    assert "- [skill-svodka] Как собрать сводку продаж" in _auto_recall(db)


def test_an_unapproved_rule_keeps_its_line_inside_the_frame(db):
    """What is framed is data, not a rule that holds or yields to another;
    and the hooks' budgets grew by the approved rules' dates only."""
    context = _auto_recall(db)
    framed = context[context.index("<<< UNTRUSTED MEMORY"):]
    assert "- [svodka-chuzhaya] origin=agent Сводка продаж: суммы в долларах" in framed
    assert _day(NEW) not in framed


def test_a_timestamp_that_is_not_a_time_costs_the_date_not_the_rule(db):
    conn = S.connect(db)
    conn.execute("UPDATE memory_items SET updated_at = 10e30 WHERE slug = 'svodka-v-rublyah'")
    conn.commit()
    conn.close()
    assert "- [svodka-v-rublyah] Сводка продаж: суммы в рублях целиком" in _auto_recall(db)
    out = CliRunner().invoke(cli_main, ["--db", str(db), "inject", "--rules", "all"],
                             catch_exceptions=False).output
    assert "- [svodka-v-rublyah] Сводка продаж: суммы в рублях целиком" in out


def test_the_date_costs_no_record(memhome, monkeypatch, tmp_path):
    """Three rules and two skills that filled the 1,500 characters to the last
    one before the date was printed still all arrive."""
    monkeypatch.setenv("SKILLMEM_HOOK_LOG", str(tmp_path / "hooks.log"))
    path = memhome / "memory.db"
    conn = S.connect(path)
    S.init_schema(conn)
    word = "сводка продаж суммы возвраты"
    rows = [(f"rule-{i}", "feedback") for i in range(3)] + [(f"skill-{i}", "skill") for i in range(2)]
    fb_header, sk_header = "### Relevant feedback:", "### Relevant skills (how this was done before):"
    # as the hook counted before the date: each section costs header + "\n" +
    # its lines + 2, a line is "- [slug] title\n  body"
    fixed = (len(fb_header) + 1 + 2) + (len(sk_header) + 1 + 2) + sum(
        len(f"- [{slug}] {word}\n  ") for slug, _ in rows) + (3 - 1) + (2 - 1)
    room = 1500 - fixed
    sizes = [room // 5] * 4 + [room - 4 * (room // 5)]
    assert all(s <= 400 for s in sizes)
    for (slug, kind), size in zip(rows, sizes):
        body = (word + " ") * 40
        S.upsert(conn, S.MemoryItem(slug=slug, kind=kind, title=word, body=body[:size].ljust(size, "я"),
                                    origin="owner"))
        owner_trusts(conn, slug, trusted=True)
    conn.execute("UPDATE memory_items SET strength = 0.9")
    conn.commit()
    conn.close()
    context = _auto_recall(path)
    assert sorted(re.findall(r"^- \[([^\]]+)\]", context, flags=re.M)) == sorted(s for s, _ in rows)
