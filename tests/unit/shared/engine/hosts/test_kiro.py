from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import EnvRef, Hook, HookEvent, Instructions, McpServer, Scope, ScopeKind, Skill, Transport
from setmyvibe.shared.engine.hosts.base import Unsupported
from setmyvibe.shared.engine.hosts.kiro import KIRO, decode, encode
from tests.fakes.ctx import make_ctx

PROJECT = "p"


def _project(tmp_path: Path):  # noqa: ANN202
    return make_ctx(KIRO, tmp_path, scope=Scope(kind=ScopeKind.PROJECT, project=tmp_path / PROJECT))


def test_paths_user_and_project(tmp_path: Path) -> None:
    user, project = make_ctx(KIRO, tmp_path), _project(tmp_path)
    home, p = tmp_path / "home", tmp_path / PROJECT
    server = McpServer(name="s", command="x")
    assert KIRO.mcp.targets(server, user)[0].location.path == home / ".kiro/settings/mcp.json"
    assert KIRO.mcp.targets(server, project)[0].location.path == p / ".kiro/settings/mcp.json"
    skill = Skill(id="s", source=tmp_path / "src")
    assert KIRO.skills.targets(skill, user)[0].location.path == home / ".kiro/skills/s"
    assert KIRO.skills.targets(skill, project)[0].location.path == p / ".kiro/skills/s"
    instr = Instructions(id="i", content="x")
    assert KIRO.instructions.targets(instr, user)[0].location.path == home / ".kiro/steering/AGENTS.md"
    assert KIRO.instructions.targets(instr, project)[0].location.path == p / "AGENTS.md"


def test_encode_stdio_and_remote(tmp_path: Path) -> None:
    ctx = make_ctx(KIRO, tmp_path)
    (stdio,) = KIRO.mcp.targets(McpServer(name="s", command="x", args=("a",), env={"K": "v"}, enabled=False), ctx)
    assert stdio.value == {"command": "x", "args": ["a"], "env": {"K": "v"}, "disabled": True}
    (remote,) = KIRO.mcp.targets(McpServer(name="h", url="https://x.invalid", headers={"A": "b"}), ctx)
    assert remote.value == {"url": "https://x.invalid", "headers": {"A": "b"}}


def test_env_reference(tmp_path: Path) -> None:
    ctx = make_ctx(KIRO, tmp_path)
    (target,) = KIRO.mcp.targets(McpServer(name="s", command="x", env={"T": EnvRef("T")}), ctx)
    assert target.value == {"command": "x", "env": {"T": "${T}"}}
    assert target.notes == ("Kiro expands ${NAME} only for variables listed in its Mcp Approved Env Vars setting",)
    (plain,) = KIRO.mcp.targets(McpServer(name="s", command="x"), ctx)
    assert plain.notes == ()


def test_blocked_fields(tmp_path: Path) -> None:
    ctx = make_ctx(KIRO, tmp_path)
    with pytest.raises(Unsupported, match="Kiro has no cwd key for MCP servers"):
        KIRO.mcp.targets(McpServer(name="s", command="x", cwd="/w"), ctx)
    with pytest.raises(Unsupported, match="Kiro has no SSE transport key"):
        KIRO.mcp.targets(McpServer(name="s", url="https://x.invalid", transport=Transport.SSE), ctx)
    with pytest.raises(Unsupported, match="Kiro documents no JSON trigger name for most hook events"):
        KIRO.hooks.targets(Hook(id="h", event=HookEvent.STOP, command=("x",)), ctx)


def test_decode_inverts_encode(tmp_path: Path) -> None:
    ctx = make_ctx(KIRO, tmp_path)
    for server in (
        McpServer(name="s", command="x", args=("a",), env={"K": "v", "T": EnvRef("T")}, enabled=False),
        McpServer(name="h", url="https://x.invalid", headers={"T": EnvRef("T")}),
    ):
        value, _ = encode(server, ctx)
        assert decode(server.name, value) == server
