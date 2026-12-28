from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest

from setmyvibe.contracts import Env, InvalidInputError, LockTimeoutError, Services
from setmyvibe.domains.configuration.operations.ledger import Ledger, LedgerRecord, VibeRegistration, ledger_lock
from setmyvibe.domains.configuration.operations.state import StatePaths
from tests.fakes.services import current_env


def _env(tmp_path: Path, timeout: str = "2") -> Env:
    return Env(
        os="linux",
        home=tmp_path / "h",
        vars={"SETMYVIBE_STATE_DIR": str(tmp_path / "state"), "SETMYVIBE_LOCK_TIMEOUT": timeout},
        cwd=tmp_path,
    )


def _record(owner: str = "o", rid: str = "mcp:a", digest: str = "h1", path: str = "/x/c.toml") -> LedgerRecord:
    return LedgerRecord(
        owner=owner,
        resource_id=rid,
        kind="mcp",
        host_ids=("codex",),
        scope="user",
        strategy="file",
        path=Path(path),
        selector=("mcp_servers", "a"),
        operation="set",
        content_hash=digest,
        hints={"created": [["mcp_servers"]], "created_file": False},
        vibe_digest="d",
        version="0.1.0",
        applied_at="2026-11-24T18:00:00Z",
    )


def test_load_missing_is_empty(tmp_path: Path) -> None:
    ledger = Ledger.load(StatePaths(_env(tmp_path)))
    assert ledger.records == () and dict(ledger.vibes) == {}


def test_save_load_round_trip(tmp_path: Path, services: Services) -> None:
    paths = StatePaths(_env(tmp_path))
    reg = VibeRegistration(digest="d", vibe={"owner": "o"}, host_ids=("codex",), scope="user", applied_at="t")
    ledger = Ledger().with_changes(add=[_record()], vibes={"o": reg})
    ledger.save(paths, services)
    again = Ledger.load(paths)
    assert again.records == ledger.records
    assert again.vibes["o"] == reg


def test_with_changes_replaces_by_key() -> None:
    ledger = Ledger().with_changes(add=[_record(digest="h1")])
    updated = ledger.with_changes(add=[_record(digest="h2")])
    assert len(updated.records) == 1 and updated.records[0].content_hash == "h2"
    dropped = updated.with_changes(drop=[updated.records[0].record_key()])
    assert dropped.records == ()


def test_queries() -> None:
    ledger = Ledger().with_changes(add=[_record("a"), _record("b", rid="mcp:b")])
    assert [r.owner for r in ledger.for_owner("a")] == ["a"]
    assert len(ledger.at_location(ledger.records[0].location_key())) == 2
    assert ledger.for_owner("a", "project:/x") == ()


def test_bad_schema_raises(tmp_path: Path, services: Services) -> None:
    paths = StatePaths(_env(tmp_path))
    paths.ensure(services)
    paths.ledger.write_text('{"schema": 2}')
    with pytest.raises(InvalidInputError):
        Ledger.load(paths)
    paths.ledger.write_text("not json")
    with pytest.raises(InvalidInputError):
        Ledger.load(paths)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes")
def test_ledger_file_is_private(tmp_path: Path, services: Services) -> None:
    paths = StatePaths(_env(tmp_path))
    Ledger().save(paths, services)
    assert paths.ledger.stat().st_mode & 0o777 == 0o600


CHILD = """
import sys, time
from pathlib import Path
from setmyvibe.domains.configuration.operations.ledger import ledger_lock
from setmyvibe.domains.configuration.operations.state import StatePaths
from tests.fakes.services import current_env, real_services
env = current_env()
with ledger_lock(StatePaths(env), env, real_services(env)):
    Path(sys.argv[1]).write_text("locked")
    time.sleep(3)
"""


def test_ledger_lock_is_exclusive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, services: Services) -> None:
    monkeypatch.setenv("SETMYVIBE_LOCK_TIMEOUT", "0.3")
    flag = tmp_path / "flag"
    child = subprocess.Popen([sys.executable, "-c", CHILD, str(flag)])
    try:
        deadline = time.monotonic() + 10
        while not flag.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        env = current_env()
        with pytest.raises(LockTimeoutError), ledger_lock(StatePaths(env), env, services):
            pass
    finally:
        child.wait(timeout=10)
