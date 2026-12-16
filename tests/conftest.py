"""Shared pytest fixtures for skillmem unit tests."""

from __future__ import annotations

import os
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _no_leaked_db(monkeypatch: pytest.MonkeyPatch) -> None:
    """`skillmem --db X` sets SKILLMEM_DB for the rest of the process (so jobs
    and default_db_path() see X); under CliRunner that process is the suite,
    and the next test inherited X — schedule job names follow it (INV-12)."""
    monkeypatch.delenv("SKILLMEM_DB", raising=False)


@pytest.fixture(autouse=True)
def _stop_recap_by_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """Through 0.13.0 Stop's recap called the model. The suite's recap tests
    were written for that and go on testing it, as SKILLMEM_RECAP_STOP_MODEL=1
    still provides. A test of the default (a mechanical note on Stop) deletes
    the variable."""
    monkeypatch.setenv("SKILLMEM_RECAP_STOP_MODEL", "1")


@pytest.fixture
def memhome(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolate SKILLMEM_HOME under tmp so tests never touch the real DB."""
    monkeypatch.setenv("SKILLMEM_HOME", str(tmp_path))
    # Hook state (recap stamps, parallel slots, logs) lives in the state dir:
    # without this the suite writes into the developer's live ~/.local/state
    # and a stamp left by one test silently debounces the next.
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    # XDG_STATE_HOME is ignored on Windows — the explicit override is the only
    # isolation that holds on every OS.
    monkeypatch.setenv("SKILLMEM_STATE_DIR", str(tmp_path / "state" / "skillmem"))
    monkeypatch.delenv("SKILLMEM_DB", raising=False)
    return tmp_path


@pytest.fixture
def conn(memhome: Path):
    """A fresh, schema-initialised in-tmp SQLite connection."""
    from skillmem import storage as S
    c = S.connect(memhome / "memory.db")
    S.init_schema(c)
    yield c
    c.close()


@pytest.fixture
def fakehome(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Pretend $HOME = tmp dir so `init`/`uninstall` patch synthetic configs."""
    monkeypatch.setenv("HOME", str(tmp_path))
    # Windows: Path.home() resolves via USERPROFILE, not HOME.
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("SKILLMEM_HOME", str(tmp_path / ".skillmem"))
    return tmp_path

@pytest.fixture
def at_terminal(monkeypatch):
    """Pretend a person is at the terminal.

    Writing a record with origin='owner' mints the owner seal, and that is gated
    on a TTY in production: a file an agent can write must not be able to declare
    itself the owner's. pytest has no terminal, so tests that mean "the owner
    typed this" say so with this fixture.
    """
    from skillmem import storage as S
    monkeypatch.setattr(S, "owner_present", lambda: True)
    return True
