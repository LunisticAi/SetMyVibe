from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import (
    EnvRef,
    Hook,
    HookEvent,
    Instructions,
    McpServer,
    Operation,
    Scope,
    ScopeKind,
    Skill,
    Transport,
)
from setmyvibe.shared.engine.hosts.base import Unsupported
from setmyvibe.shared.engine.hosts.devin import DEVIN, decode, encode
from setmyvibe.shared.engine.hosts.encoding import hook_group
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders
from tests.fakes.ctx import make_ctx, make_env

PROJECT = "p"


def _project(tmp_path: Path):  # noqa: ANN202
    return make_ctx(DEVIN, tmp_path, scope=Scope(kind=ScopeKind.PROJECT, project=tmp_path / PROJECT))


def test_skill_read_roots(tmp_path: Path) -> None:
    # Measured with `devin skills list`: Devin also lists the skills of these other agent folders.
    home, p = tmp_path / "home", tmp_path / PROJECT
    user = (".agents", ".config/devin", ".codeium/windsurf", ".claude", ".copilot", ".kiro", ".cursor", ".codex")
    project = (".agents", ".devin", ".windsurf", ".claude", ".github", ".kiro", ".cursor", ".codex")
    skills = DEVIN.skills
    assert isinstance(skills, SkillFolders)
    assert skills.read_roots(make_ctx(DEVIN, tmp_path)) == tuple(home / f / "skills" for f in user)
    assert skills.read_roots(_project(tmp_path)) == tuple(p / f / "skills" for f in project)


def test_paths_user_and_project(tmp_path: Path) -> None:
    user, project = make_ctx(DEVIN, tmp_path), _project(tmp_path)
    home, p = tmp_path / "home", tmp_path / PROJECT
    server = McpServer(name="s", command="x")
    assert DEVIN.mcp.targets(server, user)[0].location.path == home / ".config/devin/mcp_config.json"
    assert DEVIN.mcp.targets(server, project)[0].location.path == p / ".devin/mcp_config.json"
    skill = Skill(id="s", source=tmp_path / "src")
    assert DEVIN.skills.targets(skill, user)[0].location.path == home / ".agents/skills/s"
    assert DEVIN.skills.targets(skill, project)[0].location.path == p / ".agents/skills/s"
    hook = Hook(id="h", event=HookEvent.PRE_TOOL_USE, command=("x",))
    (target,) = DEVIN.hooks.targets(hook, project)
    assert target.location.path == p / ".devin/hooks.v1.json"
    assert target.location.selector == ("PreToolUse",)
    assert target.operation is Operation.LIST_ADD
    instr = Instructions(id="i", content="x")
    assert DEVIN.instructions.targets(instr, project)[0].location.path == p / "AGENTS.md"


def test_root_per_os(tmp_path: Path) -> None:
    windows = make_env(tmp_path, {"APPDATA": str(tmp_path / "roaming")}, os_name="windows")
    assert DEVIN.root(windows) == tmp_path / "roaming" / "devin"
    assert DEVIN.root(make_env(tmp_path)) == tmp_path / "home" / ".config" / "devin"
    assert DEVIN.root(make_env(tmp_path, os_name="darwin")) == tmp_path / "home" / ".config" / "devin"


def test_encode_stdio_and_remote(tmp_path: Path) -> None:
    ctx = make_ctx(DEVIN, tmp_path)
    (stdio,) = DEVIN.mcp.targets(McpServer(name="s", command="x", args=("a",), env={"K": "v"}, enabled=False), ctx)
    assert stdio.value == {"command": "x", "args": ["a"], "env": {"K": "v"}, "disabled": True}
    (http,) = DEVIN.mcp.targets(McpServer(name="h", url="https://x.invalid", headers={"A": "b"}), ctx)
    assert http.value == {"url": "https://x.invalid", "transport": "http", "headers": {"A": "b"}}
    (sse,) = DEVIN.mcp.targets(McpServer(name="e", url="https://x.invalid", transport=Transport.SSE), ctx)
    assert sse.value == {"url": "https://x.invalid", "transport": "sse"}


def test_env_reference(tmp_path: Path) -> None:
    server = McpServer(name="s", command="x", env={"T": EnvRef("T")})
    remote = McpServer(name="h", url="https://x.invalid", headers={"T": EnvRef("T")})
    with pytest.raises(Unsupported, match="T is not set in the environment"):
        DEVIN.mcp.targets(server, make_ctx(DEVIN, tmp_path))
    ctx = make_ctx(DEVIN, tmp_path, vars={"T": "val"})
    (target,) = DEVIN.mcp.targets(server, ctx)
    assert isinstance(target.value, dict) and target.value["env"] == {"T": "val"}
    (found,) = DEVIN.mcp.targets(remote, ctx)
    assert isinstance(found.value, dict) and found.value["headers"] == {"T": "val"}
    assert any("inlined T from environment" in note for note in target.notes)
    with pytest.raises(Unsupported, match="refusing to inline T into a project file"):
        DEVIN.mcp.targets(
            server,
            make_ctx(DEVIN, tmp_path, scope=Scope(kind=ScopeKind.PROJECT, project=tmp_path / "p"), vars={"T": "val"}),
        )


def test_blocked_fields(tmp_path: Path) -> None:
    user = make_ctx(DEVIN, tmp_path)
    with pytest.raises(Unsupported, match="Devin has no cwd key for MCP servers"):
        DEVIN.mcp.targets(McpServer(name="s", command="x", cwd="/w"), user)
    with pytest.raises(Unsupported, match="user rules path is not confirmed"):
        DEVIN.instructions.targets(Instructions(id="i", content="x"), user)


def test_user_hooks_in_config_json(tmp_path: Path) -> None:
    hook = Hook(id="h", event=HookEvent.PRE_TOOL_USE, command=("x",), matcher="exec")
    (target,) = DEVIN.hooks.targets(hook, make_ctx(DEVIN, tmp_path))
    assert target.location.path == tmp_path / "home" / ".config" / "devin" / "config.json"
    assert target.location.selector == ("hooks", "PreToolUse")
    assert target.operation is Operation.LIST_ADD
    assert target.value == hook_group(hook, "x")
    windows = make_ctx(DEVIN, tmp_path, vars={"APPDATA": str(tmp_path / "roaming")}, os_name="windows")
    (on_windows,) = DEVIN.hooks.targets(hook, windows)
    assert on_windows.location.path == tmp_path / "roaming" / "devin" / "config.json"


def test_decode_inverts_encode(tmp_path: Path) -> None:
    ctx = make_ctx(DEVIN, tmp_path)
    for server in (
        McpServer(name="s", command="x", args=("a",), env={"K": "v"}, enabled=False),
        McpServer(name="h", url="https://x.invalid", headers={"A": "b"}),
        McpServer(name="e", url="https://x.invalid", transport=Transport.SSE),
    ):
        value, _ = encode(server, ctx)
        assert decode(server.name, value) == server
