from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import EnvRef, Hook, HookEvent, Instructions, McpServer, Scope, ScopeKind, Skill, Transport
from setmyvibe.shared.engine.hosts.base import Unsupported
from setmyvibe.shared.engine.hosts.cline import CLINE, decode, encode
from tests.fakes.ctx import make_ctx

PROJECT = "p"


def _project(tmp_path: Path):  # noqa: ANN202
    return make_ctx(CLINE, tmp_path, scope=Scope(kind=ScopeKind.PROJECT, project=tmp_path / PROJECT))


def test_paths_user_and_project(tmp_path: Path) -> None:
    user, project = make_ctx(CLINE, tmp_path), _project(tmp_path)
    home, p = tmp_path / "home", tmp_path / PROJECT
    (target,) = CLINE.mcp.targets(McpServer(name="s", command="x"), user)
    assert target.location.path == home / ".cline/data/settings/cline_mcp_settings.json"
    assert target.location.selector == ("mcpServers", "s")
    skill = Skill(id="s", source=tmp_path / "src")
    assert CLINE.skills.targets(skill, user)[0].location.path == home / ".agents/skills/s"
    assert CLINE.skills.targets(skill, project)[0].location.path == p / ".agents/skills/s"
    assert CLINE.instructions.targets(Instructions(id="i", content="x"), project)[0].location.path == p / "AGENTS.md"


def test_encode_stdio_and_remote(tmp_path: Path) -> None:
    ctx = make_ctx(CLINE, tmp_path)
    (stdio,) = CLINE.mcp.targets(McpServer(name="s", command="x", args=("a",), env={"K": "v"}, enabled=False), ctx)
    assert stdio.value == {"command": "x", "args": ["a"], "env": {"K": "v"}, "disabled": True}
    (http,) = CLINE.mcp.targets(McpServer(name="h", url="https://x.invalid", headers={"A": "b"}), ctx)
    assert http.value == {"type": "streamableHttp", "url": "https://x.invalid", "headers": {"A": "b"}}
    (sse,) = CLINE.mcp.targets(McpServer(name="e", url="https://x.invalid", transport=Transport.SSE), ctx)
    assert sse.value == {"type": "sse", "url": "https://x.invalid"}


def test_env_reference(tmp_path: Path) -> None:
    server = McpServer(name="s", command="x", env={"T": EnvRef("T")})
    remote = McpServer(name="h", url="https://x.invalid", headers={"T": EnvRef("T")})
    with pytest.raises(Unsupported, match="T is not set in the environment"):
        CLINE.mcp.targets(server, make_ctx(CLINE, tmp_path))
    ctx = make_ctx(CLINE, tmp_path, vars={"T": "val"})
    (target,) = CLINE.mcp.targets(server, ctx)
    assert isinstance(target.value, dict) and target.value["env"] == {"T": "val"}
    (found,) = CLINE.mcp.targets(remote, ctx)
    assert isinstance(found.value, dict) and found.value["headers"] == {"T": "val"}
    assert any("inlined T from environment" in note for note in target.notes)


def test_blocked_fields(tmp_path: Path) -> None:
    user, project = make_ctx(CLINE, tmp_path), _project(tmp_path)
    with pytest.raises(Unsupported, match="Cline has no cwd key for MCP servers"):
        CLINE.mcp.targets(McpServer(name="s", command="x", cwd="/w"), user)
    with pytest.raises(Unsupported, match="Cline has no project MCP file"):
        CLINE.mcp.targets(McpServer(name="s", command="x"), project)
    with pytest.raises(Unsupported, match="one executable file per event"):
        CLINE.hooks.targets(Hook(id="h", event=HookEvent.STOP, command=("x",)), user)


def test_user_instructions_in_agents_home(tmp_path: Path) -> None:
    (target,) = CLINE.instructions.targets(Instructions(id="i", content="x"), make_ctx(CLINE, tmp_path))
    assert target.location.path == tmp_path / "home" / ".agents" / "AGENTS.md"


def test_decode_inverts_encode(tmp_path: Path) -> None:
    ctx = make_ctx(CLINE, tmp_path)
    for server in (
        McpServer(name="s", command="x", args=("a",), env={"K": "v"}, enabled=False),
        McpServer(name="h", url="https://x.invalid", headers={"A": "b"}),
        McpServer(name="e", url="https://x.invalid", transport=Transport.SSE),
    ):
        value, _ = encode(server, ctx)
        assert decode(server.name, value) == server


def test_remote_without_type_is_sse() -> None:
    assert decode("e", {"url": "https://x.invalid"}) == McpServer(
        name="e", url="https://x.invalid", transport=Transport.SSE
    )
