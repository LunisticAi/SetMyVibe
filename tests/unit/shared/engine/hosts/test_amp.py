from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import EnvRef, Hook, HookEvent, Instructions, McpServer, Scope, ScopeKind, Skill, Transport
from setmyvibe.shared.engine.hosts.amp import AMP, decode, encode
from setmyvibe.shared.engine.hosts.base import Unsupported
from tests.fakes.ctx import make_ctx

PROJECT = "p"


def _project(tmp_path: Path):  # noqa: ANN202
    return make_ctx(AMP, tmp_path, scope=Scope(kind=ScopeKind.PROJECT, project=tmp_path / PROJECT))


def test_paths_user_and_project(tmp_path: Path) -> None:
    user, project = make_ctx(AMP, tmp_path), _project(tmp_path)
    home, p = tmp_path / "home", tmp_path / PROJECT
    server = McpServer(name="s", command="x")
    (target,) = AMP.mcp.targets(server, user)
    assert target.location.path == home / ".config/amp/settings.json"
    assert target.location.selector == ("amp.mcpServers", "s")
    assert AMP.mcp.targets(server, project)[0].location.path == p / ".amp/settings.json"
    skill = Skill(id="s", source=tmp_path / "src")
    assert AMP.skills.targets(skill, user)[0].location.path == home / ".agents/skills/s"
    assert AMP.skills.targets(skill, project)[0].location.path == p / ".agents/skills/s"
    instr = Instructions(id="i", content="x")
    assert AMP.instructions.targets(instr, user)[0].location.path == home / ".config/amp/AGENTS.md"
    assert AMP.instructions.targets(instr, project)[0].location.path == p / "AGENTS.md"
    assert AMP.next_steps(project)[1] == "Run amp mcp approve <name> for each new project MCP server."
    assert AMP.next_steps(user) == ("Start a new amp session.",)


def test_hooks_are_plugin_artifacts(tmp_path: Path) -> None:
    from setmyvibe.contracts import Artifact

    hook = Hook(id="h", event=HookEvent.STOP, artifacts={"amp": Artifact(filename="p.ts", content=b"x")})
    (user,) = AMP.hooks.targets(hook, make_ctx(AMP, tmp_path))
    assert user.location.path == tmp_path / "home/.config/amp/plugins/o-h.ts"
    (project,) = AMP.hooks.targets(hook, _project(tmp_path))
    assert project.location.path == tmp_path / PROJECT / ".amp/plugins/o-h.ts"


def test_encode_stdio_and_remote(tmp_path: Path) -> None:
    ctx = make_ctx(AMP, tmp_path)
    (stdio,) = AMP.mcp.targets(McpServer(name="s", command="x", args=("a",), env={"K": "v"}), ctx)
    assert stdio.value == {"command": "x", "args": ["a"], "env": {"K": "v"}}
    (remote,) = AMP.mcp.targets(McpServer(name="h", url="https://x.invalid", headers={"A": "b"}), ctx)
    assert remote.value == {"url": "https://x.invalid", "headers": {"A": "b"}}


def test_env_reference(tmp_path: Path) -> None:
    ctx = make_ctx(AMP, tmp_path)
    (target,) = AMP.mcp.targets(McpServer(name="s", command="x", env={"T": EnvRef("T")}), ctx)
    assert target.value == {"command": "x", "env": {"T": "${T}"}}


def test_blocked_fields(tmp_path: Path) -> None:
    ctx = make_ctx(AMP, tmp_path)
    with pytest.raises(Unsupported, match="Amp has no cwd key for MCP servers"):
        AMP.mcp.targets(McpServer(name="s", command="x", cwd="/w"), ctx)
    with pytest.raises(Unsupported, match="Amp cannot store a disabled server"):
        AMP.mcp.targets(McpServer(name="s", command="x", enabled=False), ctx)
    with pytest.raises(Unsupported, match="Amp has no SSE transport key"):
        AMP.mcp.targets(McpServer(name="s", url="https://x.invalid", transport=Transport.SSE), ctx)
    with pytest.raises(Unsupported, match="Amp hooks need an Amp plugin artifact"):
        AMP.hooks.targets(Hook(id="h", event=HookEvent.STOP, command=("x",)), ctx)


def test_decode_inverts_encode(tmp_path: Path) -> None:
    ctx = make_ctx(AMP, tmp_path)
    for server in (
        McpServer(name="s", command="x", args=("a",), env={"K": "v", "T": EnvRef("T")}),
        McpServer(name="h", url="https://x.invalid", headers={"T": EnvRef("T")}),
    ):
        value, _ = encode(server, ctx)
        assert decode(server.name, value) == server


def test_settings_file_choice(tmp_path: Path) -> None:
    folder = tmp_path / "home" / ".config" / "amp"
    folder.mkdir(parents=True)
    server = McpServer(name="s", command="x")
    assert AMP.mcp.targets(server, make_ctx(AMP, tmp_path))[0].location.path == folder / "settings.json"
    (folder / "settings.jsonc").write_text("{}")
    assert AMP.mcp.targets(server, make_ctx(AMP, tmp_path))[0].location.path == folder / "settings.jsonc"
    (folder / "settings.json").write_text("{}")
    with pytest.raises(Unsupported, match="Both settings.json and settings.jsonc exist"):
        AMP.mcp.targets(server, make_ctx(AMP, tmp_path))
