from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import EnvRef, Hook, HookEvent, Instructions, McpServer, Scope, ScopeKind, Skill, Transport
from setmyvibe.shared.engine.hosts.base import Unsupported
from setmyvibe.shared.engine.hosts.zed import ZED, decode, encode
from tests.fakes.ctx import make_ctx, make_env

PROJECT = "p"


def _project(tmp_path: Path):  # noqa: ANN202
    return make_ctx(ZED, tmp_path, scope=Scope(kind=ScopeKind.PROJECT, project=tmp_path / PROJECT))


def test_paths_user_and_project(tmp_path: Path) -> None:
    user, project = make_ctx(ZED, tmp_path), _project(tmp_path)
    home, p = tmp_path / "home", tmp_path / PROJECT
    (target,) = ZED.mcp.targets(McpServer(name="s", command="x"), user)
    assert target.location.path == home / ".config/zed/settings.json"
    assert target.location.selector == ("context_servers", "s")
    skill = Skill(id="s", source=tmp_path / "src")
    assert ZED.skills.targets(skill, user)[0].location.path == home / ".agents/skills/s"
    assert ZED.skills.targets(skill, project)[0].location.path == p / ".agents/skills/s"
    instr = Instructions(id="i", content="x")
    assert ZED.instructions.targets(instr, user)[0].location.path == home / ".config/zed/AGENTS.md"
    assert ZED.instructions.targets(instr, project)[0].location.path == p / "AGENTS.md"


def test_root_per_os(tmp_path: Path) -> None:
    home = tmp_path / "home"
    assert ZED.root(make_env(tmp_path)) == home / ".config" / "zed"
    assert ZED.root(make_env(tmp_path, {"XDG_CONFIG_HOME": str(tmp_path / "xdg")})) == tmp_path / "xdg" / "zed"
    assert ZED.root(make_env(tmp_path, os_name="darwin")) == home / ".config" / "zed"
    windows = make_env(tmp_path, {"APPDATA": str(tmp_path / "roaming")}, os_name="windows")
    assert ZED.root(windows) == tmp_path / "roaming" / "Zed"


def test_encode_stdio_and_remote(tmp_path: Path) -> None:
    ctx = make_ctx(ZED, tmp_path)
    (stdio,) = ZED.mcp.targets(McpServer(name="s", command="x", args=("a",), env={"K": "v"}), ctx)
    assert stdio.value == {"command": "x", "args": ["a"], "env": {"K": "v"}}
    (remote,) = ZED.mcp.targets(McpServer(name="h", url="https://x.invalid", headers={"A": "b"}), ctx)
    assert remote.value == {"url": "https://x.invalid", "headers": {"A": "b"}}


def test_env_reference(tmp_path: Path) -> None:
    server = McpServer(name="s", command="x", env={"T": EnvRef("T")})
    remote = McpServer(name="h", url="https://x.invalid", headers={"T": EnvRef("T")})
    with pytest.raises(Unsupported, match="T is not set in the environment"):
        ZED.mcp.targets(server, make_ctx(ZED, tmp_path))
    ctx = make_ctx(ZED, tmp_path, vars={"T": "val"})
    (target,) = ZED.mcp.targets(server, ctx)
    assert isinstance(target.value, dict) and target.value["env"] == {"T": "val"}
    (found,) = ZED.mcp.targets(remote, ctx)
    assert isinstance(found.value, dict) and found.value["headers"] == {"T": "val"}
    assert any("inlined T from environment" in note for note in target.notes)


def test_blocked_fields(tmp_path: Path) -> None:
    user, project = make_ctx(ZED, tmp_path), _project(tmp_path)
    with pytest.raises(Unsupported, match="Zed has no cwd key for context servers"):
        ZED.mcp.targets(McpServer(name="s", command="x", cwd="/w"), user)
    with pytest.raises(Unsupported, match="Zed cannot store a disabled context server"):
        ZED.mcp.targets(McpServer(name="s", command="x", enabled=False), user)
    with pytest.raises(Unsupported, match="Zed has no SSE transport key"):
        ZED.mcp.targets(McpServer(name="s", url="https://x.invalid", transport=Transport.SSE), user)
    with pytest.raises(Unsupported, match="does not document context servers in project settings"):
        ZED.mcp.targets(McpServer(name="s", command="x"), project)
    with pytest.raises(Unsupported, match="Zed has no agent hooks"):
        ZED.hooks.targets(Hook(id="h", event=HookEvent.STOP, command=("x",)), user)


def test_decode_inverts_encode(tmp_path: Path) -> None:
    ctx = make_ctx(ZED, tmp_path)
    for server in (
        McpServer(name="s", command="x", args=("a",), env={"K": "v"}),
        McpServer(name="h", url="https://x.invalid", headers={"A": "b"}),
    ):
        value, _ = encode(server, ctx)
        assert decode(server.name, value) == server
