from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from setmyvibe.contracts import JournalPendingError, Vibe
from setmyvibe.domains.configuration.contracts import PendingJournal
from setmyvibe.domains.configuration.operations.journal import (
    Journal,
    JournalState,
    new_operation_id,
    read_progress,
    write_journal,
)
from setmyvibe.domains.configuration.operations.recovery import recover_all
from tests.conftest import FakeCli
from tests.fakes.driver import build
from tests.fakes.host import FAKE, FAKE_CLI, FAKE_TOML
from tests.fakes.world import World

DRIVER = Path(__file__).resolve().parents[4] / "fakes" / "driver.py"
ROOT = Path(__file__).resolve().parents[5]


def _crash(scenario: str, at: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "SETMYVIBE_TEST_CRASH_AT": at, "PYTHONPATH": str(ROOT)}
    return subprocess.run([sys.executable, str(DRIVER), scenario], env=env, capture_output=True, text=True, check=False)


def _world() -> World:
    return World([FAKE, FAKE_TOML, FAKE_CLI])


def test_prepared_journal_is_deleted(tmp_path: Path) -> None:
    world = _world()
    world.paths.ensure(world.services)
    op = new_operation_id()
    write_journal(
        world.paths,
        Journal(
            operation_id=op, created_at="t", state=JournalState.PREPARED, mutations=(), ledger_after={}, host_roots=()
        ),
        world.services,
    )
    report = recover_all(env=world.env, services=world.services)
    assert report.recovered == ((op, "rolled-back"),)
    assert not list(world.paths.journal.iterdir())


def test_committing_journal_rolls_back(tmp_path: Path, fake_cli: FakeCli) -> None:
    world = _world()
    before = world.snapshot()
    done = _crash("v1", "commit-1-after")
    assert done.returncode == 97, done.stderr
    assert world.snapshot() != before
    report = recover_all(env=world.env, services=world.services)
    assert [action for _op, action in report.recovered] == ["rolled-back"]
    assert {k: v for k, v in world.snapshot().items() if "skills-src" not in k} == {
        k: v for k, v in before.items() if "skills-src" not in k
    }
    assert world.ledger().records == ()


def test_verified_journal_rolls_forward(tmp_path: Path, fake_cli: FakeCli) -> None:
    world = _world()
    done = _crash("v1", "verified")
    assert done.returncode == 97, done.stderr
    assert world.ledger().records == ()
    report = recover_all(env=world.env, services=world.services)
    assert [action for _op, action in report.recovered] == ["rolled-forward"]
    assert len(world.ledger().records) > 0
    vibe = build("v1", world.home)
    assert vibe is not None
    assert {c.status.value for c in world.plan(vibe).changes} <= {"keep", "blocked"}


def test_foreign_change_blocks_recovery(tmp_path: Path, fake_cli: FakeCli) -> None:
    world = _world()
    done = _crash("v1", "commit-1-after")
    assert done.returncode == 97, done.stderr
    config = world.home / ".fake" / "config.jsonc"
    config.write_text('{"foreign": true}\n')
    with pytest.raises(JournalPendingError, match="cannot be recovered"):
        recover_all(env=world.env, services=world.services)
    assert list(world.paths.journal.iterdir())


_UNLOADABLE = {
    "not-json": "{",
    "not-a-mapping": "[]",
    "missing-key": '{"operation_id": "x"}',
    "unknown-mutation": json.dumps(
        {
            "operation_id": "x",
            "created_at": "t",
            "state": "prepared",
            "mutations": [{"index": 0, "kind": "other"}],
            "ledger_after": {},
            "host_roots": [],
        }
    ),
}


def _journal_with(mutation: dict[str, object]) -> str:
    return json.dumps(
        {
            "operation_id": "x",
            "created_at": "t",
            "state": "committing",
            "mutations": [mutation],
            "ledger_after": {},
            "host_roots": [],
        }
    )


_CLI = {
    "index": 0,
    "kind": "cli",
    "argv": ["tool"],
    "cwd": None,
    "inverse_argv": ["tool"],
    "inverse_cwd": None,
    "observe_path": "/x",
    "observe_selector": [],
    "expected_present": True,
    "expected_after": None,
}
_FILE = {
    "index": "q",
    "kind": "file",
    "destination": "/x",
    "expected_prior_hash": None,
    "desired_hash": "h",
    "stage_path": None,
    "backup_path": None,
    "mode": None,
}
_UNLOADABLE.update(
    {
        "index-not-int": _journal_with(_FILE),
        "argv-empty": _journal_with({**_CLI, "argv": []}),
        "inverse-argv-empty": _journal_with({**_CLI, "inverse_argv": []}),
        "argv-string": _journal_with({**_CLI, "argv": "tool"}),
        "nested": "[" * 100000,
    }
)


@pytest.mark.parametrize("line", ['{"committed": null}', "[1]", "[" * 100000], ids=["null", "list", "nested"])
def test_a_damaged_progress_line_is_skipped(line: str) -> None:
    world = _world()
    op = new_operation_id()
    folder = world.paths.journal / op
    folder.mkdir(parents=True)
    (folder / "progress.jsonl").write_text(f'{line}\n{{"committed": 2}}\n', encoding="utf-8")
    assert read_progress(world.paths, op) == [2]


@pytest.mark.parametrize("field", ["strategy", "operation"])
@pytest.mark.parametrize("scope", ["", "user"])
def test_a_verified_journal_with_a_damaged_record_leaves_the_ledger(field: str, scope: str) -> None:
    world = _world()
    record = {
        "owner": "o",
        "resource_id": "mcp:a",
        "kind": "mcp",
        "host_ids": ["fake"],
        "scope": "user",
        "strategy": "file",
        "path": "/x",
        "selector": [],
        "operation": "set",
        "content_hash": "h",
        field: "bogus",
    }
    world.paths.ensure(world.services)
    op = new_operation_id()
    journal = Journal(
        operation_id=op,
        created_at="t",
        state=JournalState.VERIFIED,
        mutations=(),
        ledger_after={"schema": 1, "records": [record], "vibes": {}},
        host_roots=(),
        scope=scope,
    )
    write_journal(world.paths, journal, world.services)
    with pytest.raises(JournalPendingError, match="bogus"):
        recover_all(env=world.env, services=world.services)
    assert (world.paths.journal / op).exists() and not world.paths.ledger.exists()


def test_a_journal_without_a_scope_does_not_write_over_a_damaged_ledger() -> None:
    world = _world()
    world.paths.ensure(world.services)
    world.paths.ledger.write_text("[]", encoding="utf-8")
    op = new_operation_id()
    journal = Journal(
        operation_id=op,
        created_at="t",
        state=JournalState.VERIFIED,
        mutations=(),
        ledger_after={"schema": 1, "records": [], "vibes": {}},
        host_roots=(),
    )
    write_journal(world.paths, journal, world.services)
    with pytest.raises(JournalPendingError, match=re.escape(str(world.paths.ledger))):
        recover_all(env=world.env, services=world.services)
    assert world.paths.ledger.read_text(encoding="utf-8") == "[]"


def _unloadable(world: World, text: str) -> Path:
    world.paths.ensure(world.services)
    folder = world.paths.journal / new_operation_id()
    folder.mkdir()
    (folder / "journal.json").write_text(text, encoding="utf-8")
    return folder


@pytest.mark.parametrize("text", _UNLOADABLE.values(), ids=_UNLOADABLE.keys())
@pytest.mark.parametrize("blocking", ["all", "user"])
def test_a_journal_that_does_not_load_blocks(text: str, blocking: str) -> None:
    world = _world()
    folder = _unloadable(world, text)
    with pytest.raises(JournalPendingError, match=re.escape(str(folder))):
        recover_all(env=world.env, services=world.services, blocking=blocking)
    assert folder.exists()


@pytest.mark.parametrize("text", _UNLOADABLE.values(), ids=_UNLOADABLE.keys())
def test_a_journal_that_does_not_load_is_listed_as_unreadable(text: str) -> None:
    world = _world()
    folder = _unloadable(world, text)
    report = recover_all(env=world.env, services=world.services, blocking="none")
    assert report.recovered == ()
    assert report.pending == (PendingJournal(folder.name, "", "unreadable", folder),)


def test_apply_runs_recovery_first(tmp_path: Path, fake_cli: FakeCli) -> None:
    world = _world()
    done = _crash("v1", "commit-1-after")
    assert done.returncode == 97, done.stderr
    vibe = build("v1", world.home)
    assert vibe is not None
    world.apply(world.plan(vibe))
    assert not list(world.paths.journal.iterdir())
    assert len(world.ledger().records) > 0
    assert isinstance(vibe, Vibe)
