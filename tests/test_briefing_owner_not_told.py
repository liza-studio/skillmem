"""Pinned rules that do not fit the briefing: the agent is told which, the
owner is told by their own commands, and the agent is not asked to pass it on.

The briefing used to end that note with "Tell the user once this session that
their pinned rules no longer fit the briefing". On a base of 500 rules with 46
pinned the agent did: the remark was in more than half of its answers, the
ones to tasks that had nothing to do with memory too. The owner reads it in
`skillmem doctor`, and in `skillmem pin` after a pin or an unpin.
"""

from __future__ import annotations

import json

import pytest
from click.testing import CliRunner

from skillmem import cli
from skillmem import storage as S
from skillmem.cli import main as cli_main
from tests import as_owner, owner_trusts

T0 = 1_780_000_000
ASKED = "pinned rules no longer fit"


@pytest.fixture(autouse=True)
def _doctor_checks_no_model(monkeypatch):
    """`skillmem doctor` must not load (or download) the embedding model here,
    and the briefing is the default one whatever the shell running the tests has."""
    monkeypatch.setattr(cli, "_semantic_report", lambda: {"status": "not checked in tests"})
    monkeypatch.delenv("SKILLMEM_BRIEFING_RULES", raising=False)


def _rule(conn, slug, *, body="do it this way", pinned=False, trusted=True, updated=T0,
          kind="feedback"):
    S.upsert(conn, S.MemoryItem(slug=slug, kind=kind, title=f"Title of {slug}", body=body,
                                origin="owner"))
    if trusted:
        owner_trusts(conn, slug, trusted=True)
    conn.execute("UPDATE memory_items SET updated_at = ?, pinned = ? WHERE slug = ?",
                 (updated, int(pinned), slug))
    conn.commit()


def _run(*args):
    with as_owner():                   # `pin` on an approved rule is the owner's alone
        result = CliRunner().invoke(cli_main, list(args), catch_exceptions=False)
    assert result.exit_code == 0, result.output
    return result.output


def _note(out):
    notes = [ln for ln in out.splitlines() if ln.startswith("note:") and "session briefing" in ln]
    assert len(notes) <= 1
    return notes[0] if notes else ""


# --- the briefing ----------------------------------------------------------------------

@pytest.mark.parametrize("fmt", ["md", "text"])
def test_the_note_of_cut_pinned_rules_does_not_ask_to_tell_the_owner(conn, memhome, fmt):
    _rule(conn, "fits", body="a" * 300, pinned=True, updated=T0 + 3)
    _rule(conn, "title-only", body="b" * 700, pinned=True, updated=T0 + 2)
    _rule(conn, "no-room", body="c" * 700, pinned=True, updated=T0 + 1)
    out = _run("inject", "--budget", "100", "--format", fmt)
    (line,) = [ln for ln in out.splitlines() if "PINNED rules that do not fit" in ln]
    # what the agent needs for the work is still there
    assert "title-only, no-room" in line
    assert "mem_get" in line and "skillmem cat" in line and "before acting" in line
    # and the note asks for nothing to be passed on
    assert "tell" not in line.lower() and "user" not in line.lower()
    assert ASKED not in out


def test_the_other_two_requests_to_tell_the_owner_are_as_they_were(conn, memhome):
    """One request is gone, not three: unapproved records and a pinned rule
    replaced by one that is not pinned are still passed on through the agent.
    This holds what is so; taking them out is a decision of its own."""
    _rule(conn, "fits", body="a" * 300, pinned=True, updated=T0 + 4)
    _rule(conn, "too-long", body="b" * 9000, pinned=True, updated=T0 + 3)
    _rule(conn, "old", body="the old way", pinned=True, updated=T0 + 2)
    _rule(conn, "new", body="the new way", updated=T0 + 1)
    with as_owner():
        S.set_supersedes(conn, "new", "old", surface="cli")
    _rule(conn, "not-yet", trusted=False)
    out = _run("inject")
    assert ASKED not in out
    fit, replaced, unapproved = (
        next(ln for ln in out.splitlines() if mark in ln)
        for mark in ("PINNED rules that do not fit", "PINNED rules replaced", "unapproved memories"))
    assert "too-long" in fit and "tell" not in fit.lower()
    assert "old (now new)" in replaced and "tell the user once" in replaced
    assert "Tell the user once this session" in unapproved


# --- `skillmem pin` ----------------------------------------------------------------------

def test_pin_says_when_a_pinned_rule_is_not_given_in_full(conn, memhome):
    _rule(conn, "fits", body="a" * 300, pinned=True, updated=T0 + 2)
    _rule(conn, "too-long", body="b" * 9000, updated=T0 + 1)
    out = _run("pin", "too-long")
    assert out.splitlines()[0] == "pinned: too-long"
    note = _note(out)
    assert "1 pinned rule is not given in full by the session briefing ('too-long')" in note
    assert "does not get its text." in note and "among them" not in note
    assert "skillmem doctor" in note and "pin <slug> --off" in note
    # counted for the stock hook and this shell, not for whatever Claude Code runs
    assert "as `skillmem init` installs it" in note and "may differ" in note


def test_pin_counts_the_rule_another_one_pushed_out_and_doctor_names_it(conn, memhome):
    """The newest pinned rule takes the room; an older one gives way. The line
    gives the count and says whether the rule just pinned is one of them; the
    names are `doctor`'s."""
    _rule(conn, "old", body="a" * 5000, pinned=True, updated=T0 + 1)
    _rule(conn, "new", body="b" * 5000, updated=T0 + 2)
    note = _note(_run("pin", "new"))
    assert "1 pinned rule is not given in full" in note and "'new'" not in note
    assert json.loads(_run("doctor"))["briefing"]["pinned_not_in_full"] == ["old"]


def test_pin_does_not_say_what_the_agent_has_instead_of_the_text(conn, memhome):
    """Of a long list the note in the briefing names what fits in a line and
    counts the rest, and a title may or may not be there: `pin` gives the
    count of rules without their text and promises no name."""
    for i in range(60):
        _rule(conn, f"pinned-rule-number-{i:02d}", body="x" * 5000, pinned=True, updated=T0 + i)
    line = next(ln for ln in _run("inject").splitlines() if "PINNED rules that do not fit" in ln)
    named = line.count("pinned-rule-number-")
    note = _note(_run("pin", "pinned-rule-number-00"))
    said = int(note.split("note: ")[1].split(" pinned")[0])
    assert 0 < named < said and f"and {said - named} more" in line
    assert "the agent does not get their text. Counted" in note
    assert "name" not in note and "title" not in note


def test_pin_counts_every_rule_not_given_in_full(conn, memhome):
    for i in range(3):
        _rule(conn, f"long-{i}", body="b" * 9000, pinned=True, updated=T0 + i)
    _rule(conn, "short", body="fits")
    note = _note(_run("pin", "short"))
    assert "3 pinned rules are not given in full by the session briefing:" in note
    assert "does not get their text" in note
    assert "('long-1' among them)" in _note(_run("pin", "long-1"))       # a repeat is a way to ask


def test_pin_does_not_say_a_rule_kept_in_a_file_is_too_long(conn, memhome):
    """A pinned rule is also cut when its text is in a file, whatever its
    length: the line must not call that "does not fit"."""
    _rule(conn, "in-a-file", body="short text")
    conn.execute("UPDATE memory_items SET body_path = 'x/in-a-file.md' WHERE slug = 'in-a-file'")
    conn.commit()
    note = _note(_run("pin", "in-a-file"))
    assert "1 pinned rule is not given in full" in note and "fit" not in note


def test_pin_counts_the_briefing_the_hook_prints_as_doctor_does(conn, memhome):
    """When the notes are long the records give way to them: `pin` must count
    that briefing (as `doctor` does), not the roomier one of the budget."""
    fits = [f"pinned-rule-that-fits-number-{i:03d}" for i in range(25)]
    cut = [f"pinned-rule-that-is-cut-number-{i:03d}" for i in range(60)]
    for i, slug in enumerate(fits):
        _rule(conn, slug, body=f"text-{i:03d} " + "ы" * 280, pinned=True, updated=T0 + 1000 + i)
    for i, slug in enumerate(cut):
        _rule(conn, slug, body="ы" * 5000, pinned=True, updated=T0 + i)
    for i in range(30):
        _rule(conn, f"rule-awaiting-reapproval-number-{i:03d}")
        owner_trusts(conn, f"rule-awaiting-reapproval-number-{i:03d}", trusted=False)
    said = int(_note(_run("pin", fits[0])).split("note: ")[1].split(" pinned")[0])
    printed = _run("inject")
    assert "YOUR OWN rules" in printed                      # the note that takes the room
    without_text = [s for s in fits if f"text-{s[-3:]} " not in printed] + cut
    assert 60 < said == len(without_text) < 85
    doctor = json.loads(_run("doctor"))["briefing"]
    assert sorted(doctor["pinned_not_in_full"]) == sorted(without_text)
    # the precondition: by the budget alone more rules would be given in full
    roomy = S.briefing(conn, max_chars=S.BRIEFING_HOOK_CHARS)
    assert len(roomy["pinned_cut"]) < said


def test_pin_says_nothing_of_the_briefing_when_every_pinned_rule_is_in_full(conn, memhome):
    _rule(conn, "always", pinned=True)
    _rule(conn, "one-more")
    assert _run("pin", "one-more") == "pinned: one-more\n"
    assert _run("pin", "one-more") == "pinned: one-more (already)\n"
    assert _run("pin", "one-more", "--off") == "unpinned: one-more\n"


def test_unpinning_says_whether_it_was_enough(conn, memhome):
    _rule(conn, "fits", body="a" * 300, pinned=True, updated=T0 + 3)
    _rule(conn, "too-long", body="b" * 9000, pinned=True, updated=T0 + 2)
    _rule(conn, "another", body="c" * 9000, pinned=True, updated=T0 + 1)
    out = _run("pin", "another", "--off")
    assert out.splitlines()[0] == "unpinned: another"
    assert "1 pinned rule is not given in full" in _note(out) and "'another'" not in _note(out)
    assert _run("pin", "too-long", "--off") == "unpinned: too-long\n"


def test_a_record_that_is_not_in_the_briefing_is_not_named_as_cut(conn, memhome):
    """An unapproved rule, a record of another kind: pinned, but the briefing
    was never going to give it; the line counts the rules that it should."""
    _rule(conn, "too-long", body="b" * 9000, pinned=True)
    _rule(conn, "not-approved", body="c" * 9000, trusted=False)
    _rule(conn, "a-skill", kind="skill", body="d" * 9000)
    for slug in ("not-approved", "a-skill"):
        note = _note(_run("pin", slug))
        assert "1 pinned rule is not given in full" in note and slug not in note


def test_the_note_of_an_archived_record_and_of_the_briefing_both_come(conn, memhome):
    _rule(conn, "too-long", body="b" * 9000, pinned=True)
    _rule(conn, "shelved", body="old")
    conn.execute("UPDATE memory_items SET lifecycle = 'archived' WHERE slug = 'shelved'")
    conn.commit()
    out = _run("pin", "shelved")
    assert "'shelved' is archived" in out and "1 pinned rule is not given in full" in _note(out)


@pytest.mark.parametrize("was, args, state", [(0, [], "pinned"), (1, ["--off"], "unpinned")])
def test_a_failure_of_the_count_does_not_fail_the_pin_and_is_said(conn, memhome, monkeypatch,
                                                                  was, args, state):
    _rule(conn, "too-long", body="b" * 9000, pinned=bool(was))

    def broken(*_a, **_k):
        raise RuntimeError("no briefing today")

    monkeypatch.setattr(cli, "_hook_briefing", broken)
    out = _run("pin", "too-long", *args)
    assert out.splitlines()[0] == f"{state}: too-long"
    assert "could not check" in _note(out) and "RuntimeError" in out and "skillmem doctor" in out
    assert conn.execute("SELECT pinned FROM memory_items WHERE slug = 'too-long'").fetchone()[0] == 1 - was


@pytest.mark.parametrize("was, args", [(0, []), (1, ["--off"])])
def test_without_the_owner_an_approved_rule_keeps_its_pin_and_nothing_is_counted(
        conn, memhome, monkeypatch, was, args):
    _rule(conn, "too-long", body="b" * 9000, pinned=bool(was))
    monkeypatch.setattr(cli, "_hook_briefing", lambda *a, **k: pytest.fail("counted"))
    result = CliRunner().invoke(cli_main, ["pin", "too-long", *args])
    assert result.exit_code != 0
    assert "only the owner" in result.output and "note:" not in result.output
    assert conn.execute("SELECT pinned FROM memory_items WHERE slug = 'too-long'").fetchone()[0] == was


def test_an_unknown_slug_is_not_counted(conn, memhome, monkeypatch):
    _rule(conn, "too-long", body="b" * 9000, pinned=True)
    monkeypatch.setattr(cli, "_hook_briefing", lambda *a, **k: pytest.fail("counted"))
    result = CliRunner().invoke(cli_main, ["pin", "no-such-rule"])
    assert result.exit_code == 1 and "not found" in result.output and "note:" not in result.output
