from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import EnvRef, Hook, HookEvent, Instructions, McpServer, Scope, ScopeKind, Skill, Transport
from setmyvibe.shared.engine.hosts.base import Unsupported
from setmyvibe.shared.engine.hosts.junie import JUNIE, decode, encode
from tests.fakes.ctx import make_ctx

PROJECT = "p"


def _project(tmp_path: Path):  # noqa: ANN202
    return make_ctx(JUNIE, tmp_path, scope=Scope(kind=ScopeKind.PROJECT, project=tmp_path / PROJECT))


def test_paths_user_and_project(tmp_path: Path) -> None:
    user, project = make_ctx(JUNIE, tmp_path), _project(tmp_path)
    home, p = tmp_path / "home", tmp_path / PROJECT
    server = McpServer(name="s", command="x")
    assert JUNIE.mcp.targets(server, user)[0].location.path == home / ".junie/mcp/mcp.json"
    assert JUNIE.mcp.targets(server, project)[0].location.path == p / ".junie/mcp/mcp.json"
    skill = Skill(id="s", source=tmp_path / "src")
    assert JUNIE.skills.targets(skill, user)[0].location.path == home / ".agents/skills/s"
    assert JUNIE.skills.targets(skill, project)[0].location.path == p / ".junie/skills/s"
    hook = Hook(id="h", event=HookEvent.SESSION_START, command=("x",), matcher="m")
    (target,) = JUNIE.hooks.targets(hook, user)
    assert target.location.path == home / ".junie/config.json"
    assert target.location.selector == ("hooks", "SessionStart")
    assert target.value == {"matcher": "m", "hooks": [{"type": "command", "command": "x"}]}
    instr = Instructions(id="i", content="x")
    assert JUNIE.instructions.targets(instr, user)[0].location.path == home / ".junie/AGENTS.md"
    assert JUNIE.instructions.targets(instr, project)[0].location.path == p / "AGENTS.md"


def test_encode_stdio_and_remote(tmp_path: Path) -> None:
    ctx = make_ctx(JUNIE, tmp_path)
    (stdio,) = JUNIE.mcp.targets(McpServer(name="s", command="x", args=("a",), env={"K": "v"}), ctx)
    assert stdio.value == {"command": "x", "args": ["a"], "env": {"K": "v"}}
    (remote,) = JUNIE.mcp.targets(McpServer(name="h", url="https://x.invalid", headers={"A": "b"}), ctx)
    assert remote.value == {"url": "https://x.invalid", "headers": {"A": "b"}}


def test_env_reference(tmp_path: Path) -> None:
    server = McpServer(name="s", command="x", env={"T": EnvRef("T")})
    remote = McpServer(name="h", url="https://x.invalid", headers={"T": EnvRef("T")})
    with pytest.raises(Unsupported, match="T is not set in the environment"):
        JUNIE.mcp.targets(server, make_ctx(JUNIE, tmp_path))
    ctx = make_ctx(JUNIE, tmp_path, vars={"T": "val"})
    (target,) = JUNIE.mcp.targets(server, ctx)
    assert isinstance(target.value, dict) and target.value["env"] == {"T": "val"}
    (found,) = JUNIE.mcp.targets(remote, ctx)
    assert isinstance(found.value, dict) and found.value["headers"] == {"T": "val"}
    assert any("inlined T from environment" in note for note in target.notes)
    with pytest.raises(Unsupported, match="refusing to inline T into a project file"):
        JUNIE.mcp.targets(
            server,
            make_ctx(JUNIE, tmp_path, scope=Scope(kind=ScopeKind.PROJECT, project=tmp_path / "p"), vars={"T": "val"}),
        )


def test_blocked_fields(tmp_path: Path) -> None:
    user, project = make_ctx(JUNIE, tmp_path), _project(tmp_path)
    with pytest.raises(Unsupported, match="Junie has no cwd key for MCP servers"):
        JUNIE.mcp.targets(McpServer(name="s", command="x", cwd="/w"), user)
    with pytest.raises(Unsupported, match="Junie cannot store a disabled server"):
        JUNIE.mcp.targets(McpServer(name="s", command="x", enabled=False), user)
    with pytest.raises(Unsupported, match="Junie has no SSE transport key"):
        JUNIE.mcp.targets(McpServer(name="s", url="https://x.invalid", transport=Transport.SSE), user)
    with pytest.raises(Unsupported, match="ignores project hooks by default"):
        JUNIE.hooks.targets(Hook(id="h", event=HookEvent.STOP, command=("x",)), project)
    assert not JUNIE.hooks.supports(Hook(id="n", event=HookEvent.NOTIFICATION, command=("x",)), user).ok


def test_decode_inverts_encode(tmp_path: Path) -> None:
    ctx = make_ctx(JUNIE, tmp_path)
    for server in (
        McpServer(name="s", command="x", args=("a",), env={"K": "v"}),
        McpServer(name="h", url="https://x.invalid", headers={"A": "b"}),
    ):
        value, _ = encode(server, ctx)
        assert decode(server.name, value) == server
