from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import McpServer, Operation, Strategy
from setmyvibe.shared.engine.hosts.base import Unsupported
from tests.fakes.ctx import make_ctx
from tests.fakes.host import FAKE_CLI
from tests.fakes.probe import FakeProbe

SERVER = McpServer(name="s", command="srv", args=("a",))


def test_cli_target_when_executable_found(tmp_path: Path) -> None:
    ctx = make_ctx(FAKE_CLI, tmp_path, probe=FakeProbe(executables={"claude"}))
    (target,) = FAKE_CLI.mcp.targets(SERVER, ctx)
    assert target.location.strategy is Strategy.CLI
    assert target.operation is Operation.CLI_SET
    assert target.cli is not None
    assert target.location.selector == ("mcpServers", "s")


def test_file_fallback_when_missing_and_not_running(tmp_path: Path) -> None:
    ctx = make_ctx(FAKE_CLI, tmp_path, probe=FakeProbe())
    (target,) = FAKE_CLI.mcp.targets(SERVER, ctx)
    assert target.location.strategy is Strategy.FILE
    assert target.operation is Operation.SET
    assert any("not found and not running" in n for n in target.notes)


def test_blocked_when_running_without_executable(tmp_path: Path) -> None:
    ctx = make_ctx(FAKE_CLI, tmp_path, probe=FakeProbe(running={"claude"}))
    with pytest.raises(Unsupported, match="running but its executable is not on PATH"):
        FAKE_CLI.mcp.targets(SERVER, ctx)


def test_cli_commands_argv(tmp_path: Path) -> None:
    ctx = make_ctx(FAKE_CLI, tmp_path, probe=FakeProbe(executables={"claude"}))
    (target,) = FAKE_CLI.mcp.targets(SERVER, ctx)
    assert target.cli is not None
    add = target.cli.set_argv({"b": 1, "a": 2})
    assert add.argv == ("claude", "mcp", "add-json", "--scope", "user", "s", '{"a":2,"b":1}')
    assert target.cli.delete_argv().argv == ("claude", "mcp", "remove", "--scope", "user", "s")
