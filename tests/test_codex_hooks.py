"""Codex CLI runs the memory's reading hooks from ``~/.codex/hooks.json``.

The payloads are the ones Codex documents (learn.chatgpt.com/docs/hooks):
the common fields plus ``turn_id``, ``model`` and a null ``transcript_path``.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from skillmem import cli as _cli
from skillmem import storage as S
from skillmem.cli import main as cli_main

BIN = Path("/v/bin/skillmem")
CODEX = {"session_id": "thr_codex_1", "transcript_path": None, "model": "gpt-x",
         "permission_mode": "default", "turn_id": "turn_1"}


def _run(db: Path, args: list[str], payload: dict) -> str:
    result = CliRunner().invoke(
        cli_main, ["--db", str(db), *args],
        input=json.dumps(payload, ensure_ascii=False), catch_exceptions=False)
    assert result.exit_code == 0, result.output
    return result.output


@pytest.fixture
def db(memhome: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.setenv("SKILLMEM_HOOK_LOG", str(tmp_path / "hooks.log"))
    monkeypatch.setenv("SKILLMEM_AUTO_RECALL_MIN_COSINE", "0")
    path = memhome / "memory.db"
    conn = S.connect(path)
    S.init_schema(conn)
    S.upsert(conn, S.MemoryItem(
        slug="feedback-deploy-rules", kind="feedback",
        title="Деплой только через deploy_gated.sh",
        body="Никаких хотфиксов напрямую на прод. Только гейт."))
    S.upsert(conn, S.MemoryItem(
        slug="skill-restart-bot", kind="skill",
        title="Рестарт бота без потери ответов",
        body="Только scripts/restart_bot.sh — дренаж in-flight."))
    conn.execute("UPDATE memory_items SET strength=0.9 WHERE slug='skill-restart-bot'")
    conn.commit()
    conn.close()
    return path


def _handlers(path: Path) -> list[tuple[str, dict]]:
    hooks = json.loads(path.read_text(encoding="utf-8"))["hooks"]
    return [(event, h) for event, groups in hooks.items() for g in groups for h in g["hooks"]]


def test_codex_gets_the_reading_hooks_once(tmp_path: Path):
    hooks_json = tmp_path / "hooks.json"
    assert all(r["changed"] for r in _cli._patch_codex_hooks(hooks_json, BIN, None))
    data = json.loads(hooks_json.read_text(encoding="utf-8"))
    assert set(data["hooks"]) == {"SessionStart", "UserPromptSubmit", "PreToolUse"}
    assert [g.get("matcher") for g in data["hooks"]["PreToolUse"]] == ["Bash"]
    for _event, h in _handlers(hooks_json):
        assert h["type"] == "command"
        assert h["additionalContextLimit"] == _cli.CODEX_CONTEXT_LIMIT
    # nothing that summarises a Claude Code transcript with `claude -p`
    assert "session-recap" not in hooks_json.read_text(encoding="utf-8")
    assert not any(r["changed"] for r in _cli._patch_codex_hooks(hooks_json, BIN, None))
    assert json.loads(hooks_json.read_text(encoding="utf-8")) == data


def test_uninstall_leaves_the_owners_codex_hooks(tmp_path: Path):
    hooks_json = tmp_path / "hooks.json"
    own = {"type": "command", "command": "python3 ~/.codex/hooks/mine.py"}
    hooks_json.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [own]}]}}), encoding="utf-8")
    _cli._patch_codex_hooks(hooks_json, BIN, None)
    assert _cli._unpatch_settings(hooks_json)["changed"]
    assert json.loads(hooks_json.read_text(encoding="utf-8"))["hooks"] == {"Stop": [{"hooks": [own]}]}


def test_init_codex_writes_hooks_and_uninstall_removes_them(fakehome: Path):
    (fakehome / ".codex").mkdir()
    runner = CliRunner()
    result = runner.invoke(cli_main, ["init", "--codex"], catch_exceptions=False)
    assert result.exit_code == 0, result.output
    assert "/hooks" in result.output                    # Codex wants them reviewed
    hooks_json = fakehome / ".codex" / "hooks.json"
    assert {e for e, _ in _handlers(hooks_json)} == {"SessionStart", "UserPromptSubmit", "PreToolUse"}
    result = runner.invoke(cli_main, ["uninstall", "--keep-db"], catch_exceptions=False)
    assert result.exit_code == 0, result.output
    assert _handlers(hooks_json) == []


def test_init_codex_without_hooks_writes_none(fakehome: Path):
    (fakehome / ".codex").mkdir()
    result = CliRunner().invoke(cli_main, ["init", "--codex", "--hooks", "minimal"],
                                catch_exceptions=False)
    assert result.exit_code == 0, result.output
    assert not (fakehome / ".codex" / "hooks.json").exists()


def test_a_codex_prompt_is_answered_in_the_shape_codex_reads(db: Path):
    out = _run(db, ["hook", "auto-recall"], {
        **CODEX, "cwd": "/work", "hook_event_name": "UserPromptSubmit",
        "prompt": "как правильно задеплоить хотфикс и рестартовать бота на проде"})
    spec = json.loads(out)["hookSpecificOutput"]
    assert spec["hookEventName"] == "UserPromptSubmit"
    assert "deploy_gated" in spec["additionalContext"]


def test_a_codex_shell_command_recalls_before_it_runs(db: Path):
    out = _run(db, ["hook", "tool-recall"], {
        **CODEX, "cwd": "/work", "hook_event_name": "PreToolUse", "tool_name": "Bash",
        "tool_use_id": "call_1",
        "tool_input": {"command": "bash scripts/restart_bot.sh деплой прод"}})
    spec = json.loads(out)["hookSpecificOutput"]
    assert spec["hookEventName"] == "PreToolUse"
    assert "restart_bot" in spec["additionalContext"]


def test_a_codex_session_start_is_briefed(db: Path):
    out = _run(db, ["inject", "--types", "user,feedback", "--budget", "2000"], {
        **CODEX, "cwd": "/work", "hook_event_name": "SessionStart", "source": "startup"})
    assert out.strip()                                   # plain text or JSON: Codex takes both


def test_codex_is_told_where_claude_left_off(db: Path, fakehome: Path, tmp_path: Path):
    """Codex's transcript is not under ~/.claude: the notes are found by the
    folder the session runs in, where Claude Code's sessions left them."""
    from skillmem import hooks as H

    work = tmp_path / "work"
    work.mkdir()
    mem = H.claude_project_dir(work) / "memory"
    mem.mkdir(parents=True)
    (mem / "session-2026-12-18-1200-aaaa.md").write_text(
        "---\nname: x\ndescription: \"y\"\n---\n\n## DONE\nПеренесли хуки на Codex\n",
        encoding="utf-8")
    out = _run(db, ["hook", "session-history"], {
        **CODEX, "cwd": str(work), "hook_event_name": "SessionStart", "source": "startup"})
    spec = json.loads(out)["hookSpecificOutput"]
    assert spec["hookEventName"] == "SessionStart"
    assert "Перенесли хуки на Codex" in spec["additionalContext"]
    # a folder Claude Code never worked in: nothing, and no error
    assert _run(db, ["hook", "session-history"], {
        **CODEX, "cwd": str(tmp_path), "hook_event_name": "SessionStart",
        "source": "startup"}).strip() == ""
