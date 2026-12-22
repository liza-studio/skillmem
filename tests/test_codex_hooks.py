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
EVENTS = {"SessionStart", "UserPromptSubmit", "PreToolUse", "Stop"}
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
    # SessionEnd's recap is `claude -p`, and Codex gives that event 3 seconds
    assert set(data["hooks"]) == EVENTS
    assert [g.get("matcher") for g in data["hooks"]["PreToolUse"]] == ["Bash"]
    for event, h in _handlers(hooks_json):
        assert h["type"] == "command"
        # where a hook adds no context Codex warns about the key
        assert h.get("additionalContextLimit") == (
            None if event == "Stop" else _cli.CODEX_CONTEXT_LIMIT)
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
    assert {e for e, _ in _handlers(hooks_json)} == EVENTS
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


# --------------------------------------------------------------------------- #
# Codex → Claude Code: what a Codex session did is left where the project's
# notes are, put together from its rollout with no model
# --------------------------------------------------------------------------- #

def _item(payload: dict) -> str:
    return json.dumps({"timestamp": "2026-12-19T10:00:00Z", "type": "response_item",
                       "payload": payload}, ensure_ascii=False)


def _rollout(path: Path, cwd: Path) -> None:
    def said(role: str, *texts: str, **more) -> str:
        kind = "input_text" if role == "user" else "output_text"
        return _item({"type": "message", "role": role, **more,
                      "content": [{"type": kind, "text": t} for t in texts]})

    lines = [
        json.dumps({"type": "session_meta", "payload": {"id": "thr", "cwd": str(cwd)}}),
        said("developer", "You are Codex."),
        said("user", "# AGENTS.md instructions for /x\n\n<INSTRUCTIONS>\nНе трогать прод.\n</INSTRUCTIONS>"),
        said("user", "<environment_context>\n  <cwd>/x</cwd>\n</environment_context>",
             "почини падение теста импорта на macOS"),
        said("assistant", "Смотрю тест.", phase="commentary"),
        _item({"type": "custom_tool_call", "name": "exec", "input": "await tools.shell('pytest')"}),
        _item({"type": "custom_tool_call_output", "call_id": "c1", "output": "1 failed"}),
        _item({"type": "custom_tool_call", "name": "apply_patch",
               "input": "*** Begin Patch\n*** Update File: skillmem/migrate.py\n@@\n-a\n+b\n*** End Patch"}),
        _item({"type": "function_call", "name": "exec", "arguments": "{}"}),
        _item({"type": "reasoning", "summary": [], "encrypted_content": "zzz"}),
        said("assistant", "Импорт теперь держит блокировку целиком, тест проходит.",
             phase="final_answer"),
    ]
    lines += [json.dumps({"type": "event_msg", "payload": {"type": "token_count"}})] * 15
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_what_a_codex_session_did_is_left_for_the_next_agent(db: Path, fakehome: Path,
                                                            tmp_path: Path, monkeypatch):
    from skillmem import hooks as H

    monkeypatch.setenv("SKILLMEM_DB", str(db))
    monkeypatch.delenv("SKILLMEM_NO_RECAP", raising=False)
    monkeypatch.delenv("SKILLMEM_RECAP_STOP_MODEL", raising=False)
    monkeypatch.setattr(H.shutil, "which", lambda *_: None)      # no `claude` on this machine
    work = tmp_path / "work"
    work.mkdir()
    rollout = tmp_path / "codex" / "sessions" / "rollout-1.jsonl"
    rollout.parent.mkdir(parents=True)
    _rollout(rollout, work)
    stop = {**CODEX, "session_id": "0199aaaa-bbbb-cccc-dddd-eeeeffff0000", "cwd": str(work),
            "transcript_path": str(rollout), "hook_event_name": "Stop",
            "stop_hook_active": False, "last_assistant_message": "…"}
    # Codex takes nothing or JSON from a Stop hook: plain text is an error there
    assert _run(db, ["hook", "session-recap"], stop).strip() == ""
    log = (tmp_path / "hooks.log").read_text(encoding="utf-8")
    notes = list((H.claude_project_dir(work) / "memory").glob("session-*.md"))
    assert len(notes) == 1, log
    note = notes[0].read_text(encoding="utf-8")
    assert "recap: mechanical" in note and ", Codex" in note
    assert "почини падение теста импорта на macOS" in note
    assert "тест проходит" in note                       # the answer, not the progress note
    assert "skillmem/migrate.py" in note and "exec ×2" in note
    for plumbing in ("environment_context", "You are Codex", "AGENTS.md", "Смотрю тест", "zzz", "1 failed"):
        assert plumbing not in note
    assert not list(rollout.parent.glob("memory/*"))     # nothing next to Codex's own files
    assert S.get(S.connect(db), notes[0].stem) is not None, log

    # the next Claude Code session of that folder is told
    claude = {"session_id": "claude-1", "hook_event_name": "SessionStart", "source": "startup",
              "transcript_path": str(H.claude_project_dir(work) / "abc.jsonl")}
    shown = json.loads(_run(db, ["hook", "session-history"], claude))
    assert "тест проходит" in shown["hookSpecificOutput"]["additionalContext"]


def test_a_claude_transcript_is_read_as_before(tmp_path: Path):
    from skillmem import hooks as H

    rec = {"type": "user", "message": {"content": "сделай отчёт за ноябрь по кассе"}}
    assert H._as_claude(rec) is rec
    assert H._as_claude({"type": "response_item", "payload": {"type": "reasoning"}}) is None
    transcript = tmp_path / "t.jsonl"
    transcript.write_text(json.dumps(rec, ensure_ascii=False) + "\n", encoding="utf-8")
    assert H._codex_cwd(transcript) is None
    assert "отчёт за ноябрь" in H._mechanical_note(transcript)


# --------------------------------------------------------------------------- #
# Gemini CLI: ~/.gemini/settings.json, its event names, milliseconds
# (github.com/google-gemini/gemini-cli docs/hooks/reference.md)
# --------------------------------------------------------------------------- #

GEMINI = {"session_id": "gem-1", "transcript_path": "/nowhere/session.json",
          "timestamp": "2026-12-21T10:00:00Z"}


def test_init_gemini_writes_hooks_beside_the_mcp_entry_and_uninstall_removes_them(fakehome: Path):
    settings = fakehome / ".gemini" / "settings.json"
    settings.parent.mkdir()
    own = {"name": "mine", "type": "command", "command": "~/.gemini/hooks/mine.sh"}
    settings.write_text(json.dumps({"theme": "dark", "hooks": {"BeforeTool": [{"hooks": [own]}]}}),
                        encoding="utf-8")
    runner = CliRunner()
    result = runner.invoke(cli_main, ["init", "--gemini"], catch_exceptions=False)
    assert result.exit_code == 0, result.output
    data = json.loads(settings.read_text(encoding="utf-8"))
    assert "skillmem" in data["mcpServers"] and data["theme"] == "dark"
    ours = [(e, h) for e, h in _handlers(settings) if h != own]
    assert [e for e, _ in ours] == ["SessionStart", "SessionStart", "BeforeAgent"]
    assert all(h["timeout"] == 10_000 for _, h in ours)          # milliseconds there
    result = runner.invoke(cli_main, ["uninstall", "--keep-db"], catch_exceptions=False)
    assert result.exit_code == 0, result.output
    assert _handlers(settings) == [("BeforeTool", own)]


def test_init_gemini_without_hooks_writes_none(fakehome: Path):
    result = CliRunner().invoke(cli_main, ["init", "--gemini", "--hooks", "minimal"],
                                catch_exceptions=False)
    assert result.exit_code == 0, result.output
    assert "hooks" not in json.loads(
        (fakehome / ".gemini" / "settings.json").read_text(encoding="utf-8"))


def test_a_gemini_prompt_is_answered_by_the_name_gemini_gave_the_event(db: Path):
    out = _run(db, ["hook", "auto-recall"], {
        **GEMINI, "cwd": "/work", "hook_event_name": "BeforeAgent",
        "prompt": "как правильно задеплоить хотфикс и рестартовать бота на проде"})
    spec = json.loads(out)["hookSpecificOutput"]       # JSON and nothing else on stdout
    assert spec["hookEventName"] == "BeforeAgent"
    assert "deploy_gated" in spec["additionalContext"]


def test_gemini_is_told_where_the_other_agents_left_off(db: Path, fakehome: Path, tmp_path: Path):
    from skillmem import hooks as H

    work = tmp_path / "work"
    work.mkdir()
    mem = H.claude_project_dir(work) / "memory"
    mem.mkdir(parents=True)
    (mem / "session-2026-12-18-1200-aaaa.md").write_text(
        "---\nname: x\ndescription: \"y\"\n---\n\n## DONE\nПеренесли хуки на Codex\n",
        encoding="utf-8")
    out = _run(db, ["hook", "session-history"], {
        **GEMINI, "cwd": str(work), "hook_event_name": "SessionStart", "source": "startup"})
    assert "Перенесли хуки на Codex" in json.loads(out)["hookSpecificOutput"]["additionalContext"]
