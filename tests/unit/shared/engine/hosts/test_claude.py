from __future__ import annotations

import json
from pathlib import Path

import pytest

from setmyvibe.contracts import (
    EnvRef,
    Hook,
    HookEvent,
    McpServer,
    Operation,
    Scope,
    ScopeKind,
    Setting,
    Strategy,
    Transport,
    Vibe,
)
from setmyvibe.shared.engine.hosts.base import Unsupported
from setmyvibe.shared.engine.hosts.claude import CLAUDE, claude_json, root
from tests.fakes.ctx import make_ctx, make_env
from tests.fakes.probe import FakeProbe
from tests.fakes.world import World

STDIO = McpServer(name="s", command="srv", args=("a",), env={"L": "info", "T": EnvRef("T")})


def _project(tmp_path: Path, variant: str | None = None) -> Scope:
    return Scope(kind=ScopeKind.PROJECT, project=tmp_path / "proj", variant=variant)


def test_root_honors_claude_config_dir(tmp_path: Path) -> None:
    plain = make_env(tmp_path)
    assert root(plain) == plain.home / ".claude" and claude_json(plain) == plain.home / ".claude.json"
    custom = make_env(tmp_path, {"CLAUDE_CONFIG_DIR": str(tmp_path / "cfg")})
    assert root(custom) == tmp_path / "cfg" and claude_json(custom) == tmp_path / "cfg" / ".claude.json"


def test_encode_stdio_http_sse(tmp_path: Path) -> None:
    ctx = make_ctx(CLAUDE, tmp_path, probe=FakeProbe(executables={"claude"}))
    (stdio,) = CLAUDE.mcp.targets(STDIO, ctx)
    assert stdio.value == {
        "type": "stdio",
        "command": "srv",
        "args": ["a"],
        "env": {"L": "info", "T": "${T}"},
    }
    (http,) = CLAUDE.mcp.targets(McpServer(name="h", url="https://x.invalid", headers={"A": EnvRef("A")}), ctx)
    assert http.value == {"type": "http", "url": "https://x.invalid", "headers": {"A": "${A}"}}
    (sse,) = CLAUDE.mcp.targets(McpServer(name="e", url="https://x.invalid", transport=Transport.SSE), ctx)
    assert sse.value == {"type": "sse", "url": "https://x.invalid"}


def test_claude_json_entries_always_have_args(tmp_path: Path) -> None:
    # claude mcp add-json stores "args": [] for every stdio server; the expected value must hold the same.
    found = FakeProbe(executables={"claude"})
    contexts = (
        make_ctx(CLAUDE, tmp_path, probe=found),
        make_ctx(CLAUDE, tmp_path, scope=_project(tmp_path, "local"), probe=found),
        make_ctx(CLAUDE, tmp_path, probe=FakeProbe()),
    )
    for ctx in contexts:
        (bare,) = CLAUDE.mcp.targets(McpServer(name="s", command="x"), ctx)
        assert bare.value == {"type": "stdio", "command": "x", "args": []}
        (with_env,) = CLAUDE.mcp.targets(McpServer(name="s", command="x", env={"K": "V"}), ctx)
        assert with_env.value == {"type": "stdio", "command": "x", "args": [], "env": {"K": "V"}}


def test_mcp_json_entry_has_no_empty_args(tmp_path: Path) -> None:
    # Other agents share .mcp.json and write no empty "args"; Claude Code reads the entry without it.
    ctx = make_ctx(CLAUDE, tmp_path, scope=_project(tmp_path), probe=FakeProbe(executables={"claude"}))
    (bare,) = CLAUDE.mcp.targets(McpServer(name="s", command="x"), ctx)
    assert bare.value == {"type": "stdio", "command": "x"}


def test_cwd_and_disabled_blocked(tmp_path: Path) -> None:
    ctx = make_ctx(CLAUDE, tmp_path, probe=FakeProbe(executables={"claude"}))
    with pytest.raises(Unsupported, match="no cwd key"):
        CLAUDE.mcp.targets(McpServer(name="s", command="x", cwd="/w"), ctx)
    with pytest.raises(Unsupported, match="cannot store a disabled"):
        CLAUDE.mcp.targets(McpServer(name="s", command="x", enabled=False), ctx)


def test_startup_timeout_dropped_with_note(tmp_path: Path) -> None:
    ctx = make_ctx(CLAUDE, tmp_path, probe=FakeProbe(executables={"claude"}))
    (target,) = CLAUDE.mcp.targets(McpServer(name="s", command="x", startup_timeout_seconds=60), ctx)
    assert target.notes == ("Claude Code ignores startup_timeout_seconds (it uses MCP_TIMEOUT)",)
    assert "startup_timeout_seconds" not in str(target.value)


def test_user_scope_uses_cli_argv(tmp_path: Path) -> None:
    ctx = make_ctx(CLAUDE, tmp_path, probe=FakeProbe(executables={"claude"}))
    (target,) = CLAUDE.mcp.targets(McpServer(name="s", command="x"), ctx)
    assert target.location.strategy is Strategy.CLI and target.operation is Operation.CLI_SET
    assert target.location.selector == ("mcpServers", "s")
    assert target.cli is not None
    assert target.cli.set_argv({"a": 1}).argv == ("claude", "mcp", "add-json", "--scope", "user", "s", '{"a":1}')
    assert target.cli.delete_argv().argv == ("claude", "mcp", "remove", "--scope", "user", "s")


def test_local_scope_uses_cli_with_cwd(tmp_path: Path) -> None:
    scope = _project(tmp_path, "local")
    ctx = make_ctx(CLAUDE, tmp_path, scope=scope, probe=FakeProbe(executables={"claude"}))
    (target,) = CLAUDE.mcp.targets(McpServer(name="s", command="x"), ctx)
    assert target.location.selector == ("projects", (tmp_path / "proj").as_posix(), "mcpServers", "s")
    assert target.cli is not None
    spec = target.cli.set_argv({})
    assert spec.argv[:5] == ("claude", "mcp", "add-json", "--scope", "local") and spec.cwd == tmp_path / "proj"


def test_project_scope_uses_mcp_json(tmp_path: Path) -> None:
    ctx = make_ctx(CLAUDE, tmp_path, scope=_project(tmp_path), probe=FakeProbe(executables={"claude"}))
    (target,) = CLAUDE.mcp.targets(McpServer(name="s", command="x"), ctx)
    assert target.location.strategy is Strategy.FILE
    assert target.location.path == tmp_path / "proj" / ".mcp.json"


def test_file_fallback_when_cli_missing(tmp_path: Path) -> None:
    ctx = make_ctx(CLAUDE, tmp_path, probe=FakeProbe())
    (target,) = CLAUDE.mcp.targets(McpServer(name="s", command="x"), ctx)
    assert target.location.strategy is Strategy.FILE
    assert target.location.path == tmp_path / "home" / ".claude.json"
    assert any("not found and not running" in n for n in target.notes)


def test_file_fallback_of_local_scope_writes_the_project_entry(tmp_path: Path) -> None:
    ctx = make_ctx(CLAUDE, tmp_path, scope=_project(tmp_path, "local"), probe=FakeProbe())
    (target,) = CLAUDE.mcp.targets(McpServer(name="s", command="x"), ctx)
    assert target.location.strategy is Strategy.FILE
    assert target.location.path == tmp_path / "home" / ".claude.json"
    assert target.location.selector == ("projects", (tmp_path / "proj").as_posix(), "mcpServers", "s")


def test_local_scope_without_the_executable_applies_and_removes(tmp_path: Path) -> None:
    world = World([CLAUDE], probe=FakeProbe())
    scope = _project(tmp_path, "local")
    (tmp_path / "proj").mkdir()
    config = world.home / ".claude.json"
    config.write_text('{"mcpServers": {"s": {"command": "theirs"}}}\n', encoding="utf-8")
    world.apply(world.plan(Vibe(owner="o", resources=(McpServer(name="s", command="x"),)), scope=scope))
    data = json.loads(config.read_text(encoding="utf-8"))
    assert data["mcpServers"] == {"s": {"command": "theirs"}}
    project = (tmp_path / "proj").as_posix()
    assert data["projects"][project]["mcpServers"]["s"] == {"type": "stdio", "command": "x", "args": []}
    removal = world.remove_plan("o", scope=scope)
    assert [(c.status.value, bool(c.edits)) for c in removal.changes] == [("remove", True)]
    world.apply(removal)
    assert json.loads(config.read_text(encoding="utf-8")) == {"mcpServers": {"s": {"command": "theirs"}}}


def test_hook_entry_shape(tmp_path: Path) -> None:
    ctx = make_ctx(CLAUDE, tmp_path)
    hook = Hook(id="h", event=HookEvent.PRE_TOOL_USE, command=("ruff", "check"), matcher="Edit", timeout_seconds=30)
    (target,) = CLAUDE.hooks.targets(hook, ctx)
    assert target.location.selector == ("hooks", "PreToolUse")
    assert target.value == {"matcher": "Edit", "hooks": [{"type": "command", "command": "ruff check", "timeout": 30}]}
    local = make_ctx(CLAUDE, tmp_path, scope=_project(tmp_path, "local"))
    (local_target,) = CLAUDE.hooks.targets(hook, local)
    assert local_target.location.path == tmp_path / "proj" / ".claude" / "settings.local.json"


def test_typed_settings(tmp_path: Path) -> None:
    ctx = make_ctx(CLAUDE, tmp_path)
    allow = CLAUDE.settings.targets(Setting(key="claude.permissions.allow", value=["a", "b"]), ctx)
    assert [t.value for t in allow] == ["a", "b"] and allow[0].location.selector == ("permissions", "allow")
    env = CLAUDE.settings.targets(Setting(key="claude.env", value={"K": "v"}), ctx)
    assert env[0].location.selector == ("env", "K")
    with pytest.raises(Exception, match="list of strings"):
        CLAUDE.settings.targets(Setting(key="claude.permissions.deny", value="x"), ctx)


def test_instructions_paths(tmp_path: Path) -> None:
    from setmyvibe.contracts import Instructions

    instr = Instructions(id="i", content="x")
    assert CLAUDE.instructions.targets(instr, make_ctx(CLAUDE, tmp_path))[0].location.path.name == "CLAUDE.md"
    local = make_ctx(CLAUDE, tmp_path, scope=_project(tmp_path, "local"))
    assert CLAUDE.instructions.targets(instr, local)[0].location.path.name == "CLAUDE.local.md"


def test_detection_install_paths(tmp_path: Path) -> None:
    posix = CLAUDE.detect.install_paths(make_env(tmp_path))
    assert [p.name for p in posix] == ["claude", "claude"]
    windows = CLAUDE.detect.install_paths(make_env(tmp_path, os_name="windows"))
    assert [p.name for p in windows] == ["claude.exe"]


def test_decode_round_trip() -> None:
    server = CLAUDE.mcp.decode("s", {"type": "stdio", "command": "x", "args": ["a"], "env": {"T": "${T}", "L": "1"}})
    assert server == McpServer(name="s", command="x", args=("a",), env={"T": EnvRef("T"), "L": "1"})
    assert CLAUDE.mcp.decode("s", "nonsense") is None
