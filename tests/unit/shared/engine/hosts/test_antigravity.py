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
from setmyvibe.domains.configuration.engine.redaction import REDACTED, render_diff
from setmyvibe.shared.engine.hosts.antigravity import ANTIGRAVITY, decode, encode
from setmyvibe.shared.engine.hosts.base import Unsupported
from tests.fakes.ctx import make_ctx

PROJECT = "p"


def _project(tmp_path: Path):  # noqa: ANN202
    return make_ctx(ANTIGRAVITY, tmp_path, scope=Scope(kind=ScopeKind.PROJECT, project=tmp_path / PROJECT))


def test_paths_user_and_project(tmp_path: Path) -> None:
    user, project = make_ctx(ANTIGRAVITY, tmp_path), _project(tmp_path)
    home, p = tmp_path / "home", tmp_path / PROJECT
    server = McpServer(name="s", command="x")
    assert ANTIGRAVITY.mcp.targets(server, user)[0].location.path == home / ".gemini/config/mcp_config.json"
    assert ANTIGRAVITY.mcp.targets(server, project)[0].location.path == p / ".agents/mcp_config.json"
    skill = Skill(id="s", source=tmp_path / "src")
    assert ANTIGRAVITY.skills.targets(skill, user)[0].location.path == home / ".gemini/config/skills/s"
    assert ANTIGRAVITY.skills.targets(skill, project)[0].location.path == p / ".agents/skills/s"
    hook = Hook(id="h", event=HookEvent.STOP, command=("x",))
    assert ANTIGRAVITY.hooks.targets(hook, user)[0].location.path == home / ".gemini/config/hooks.json"
    assert ANTIGRAVITY.hooks.targets(hook, project)[0].location.path == p / ".agents/hooks.json"
    instr = Instructions(id="i", content="x")
    assert ANTIGRAVITY.instructions.targets(instr, user)[0].location.path == home / ".gemini/config/AGENTS.md"
    assert ANTIGRAVITY.instructions.targets(instr, project)[0].location.path == p / "AGENTS.md"


def test_encode_stdio_and_remote(tmp_path: Path) -> None:
    ctx = make_ctx(ANTIGRAVITY, tmp_path)
    stdio = McpServer(name="s", command="x", args=("a",), env={"K": "v"}, cwd="/w")
    (target,) = ANTIGRAVITY.mcp.targets(stdio, ctx)
    assert target.location.selector == ("mcpServers", "s")
    assert target.value == {"command": "x", "args": ["a"], "env": {"K": "v"}, "cwd": "/w"}
    (remote,) = ANTIGRAVITY.mcp.targets(McpServer(name="h", url="https://x.invalid", headers={"A": "b"}), ctx)
    assert remote.value == {"serverUrl": "https://x.invalid", "headers": {"A": "b"}}
    (off,) = ANTIGRAVITY.mcp.targets(McpServer(name="s", command="x", enabled=False), ctx)
    assert off.value == {"command": "x", "disabled": True}


def test_env_reference(tmp_path: Path) -> None:
    server = McpServer(name="s", command="x", env={"T": EnvRef("T")})
    remote = McpServer(name="h", url="https://x.invalid", headers={"T": EnvRef("T")})
    with pytest.raises(Unsupported, match="T is not set in the environment"):
        ANTIGRAVITY.mcp.targets(server, make_ctx(ANTIGRAVITY, tmp_path))
    ctx = make_ctx(ANTIGRAVITY, tmp_path, vars={"T": "val"})
    (target,) = ANTIGRAVITY.mcp.targets(server, ctx)
    assert isinstance(target.value, dict) and target.value["env"] == {"T": "val"}
    (found,) = ANTIGRAVITY.mcp.targets(remote, ctx)
    assert isinstance(found.value, dict) and found.value["headers"] == {"T": "val"}
    assert any("inlined T from environment" in note for note in target.notes)
    with pytest.raises(Unsupported, match="refusing to inline T into a project file"):
        ANTIGRAVITY.mcp.targets(
            server,
            make_ctx(
                ANTIGRAVITY, tmp_path, scope=Scope(kind=ScopeKind.PROJECT, project=tmp_path / "p"), vars={"T": "val"}
            ),
        )


def test_resolved_env_value_is_redacted_in_the_diff(tmp_path: Path) -> None:
    ctx = make_ctx(ANTIGRAVITY, tmp_path, vars={"T": "s3cr3t-value"})
    (target,) = ANTIGRAVITY.mcp.targets(McpServer(name="s", command="x", env={"T": EnvRef("T")}), ctx)
    assert isinstance(target.value, dict) and target.value["env"] == {"T": "s3cr3t-value"}
    diff = render_diff(None, target.value)
    assert REDACTED in diff and "s3cr3t-value" not in diff


def test_blocked_fields(tmp_path: Path) -> None:
    ctx = make_ctx(ANTIGRAVITY, tmp_path)
    with pytest.raises(Unsupported, match="only Streamable HTTP"):
        ANTIGRAVITY.mcp.targets(McpServer(name="s", url="https://x.invalid", transport=Transport.SSE), ctx)


def test_decode_inverts_encode(tmp_path: Path) -> None:
    ctx = make_ctx(ANTIGRAVITY, tmp_path)
    for server in (
        McpServer(name="s", command="x", args=("a",), env={"K": "v"}, cwd="/w", enabled=False),
        McpServer(name="h", url="https://x.invalid", headers={"A": "b"}),
    ):
        value, _ = encode(server, ctx)
        assert decode(server.name, value) == server
    assert decode("u", {"url": "https://x.invalid"}) == McpServer(name="u", url="https://x.invalid")


def test_hooks_named_keys(tmp_path: Path) -> None:
    ctx = make_ctx(ANTIGRAVITY, tmp_path)
    (pre,) = ANTIGRAVITY.hooks.targets(Hook(id="h", event=HookEvent.PRE_TOOL_USE, command=("x",), matcher="m"), ctx)
    assert pre.location.selector == ("o-h",) and pre.operation is Operation.SET
    assert pre.value == {"PreToolUse": [{"matcher": "m", "hooks": [{"type": "command", "command": "x"}]}]}
    (start,) = ANTIGRAVITY.hooks.targets(Hook(id="h", event=HookEvent.SESSION_START, command=("x",)), ctx)
    assert start.value == {"SessionStart": [{"type": "command", "command": "x"}]}
    with pytest.raises(Unsupported, match="ignores a matcher on SessionStart"):
        ANTIGRAVITY.hooks.targets(Hook(id="h", event=HookEvent.SESSION_START, command=("x",), matcher="m"), ctx)
    assert not ANTIGRAVITY.hooks.supports(Hook(id="n", event=HookEvent.NOTIFICATION, command=("x",)), ctx).ok


def test_skills_forbid_symlinks_and_read_the_shared_folder(tmp_path: Path) -> None:
    assert ANTIGRAVITY.skills.allows_symlinks is False  # type: ignore[attr-defined]
    skill = Skill(id="s", source=tmp_path / "src")
    home, p = tmp_path / "home", tmp_path / PROJECT
    (user,) = ANTIGRAVITY.skills.targets(skill, make_ctx(ANTIGRAVITY, tmp_path))
    assert user.reads == (home / ".gemini/config/skills", home / ".agents/skills")
    (project,) = ANTIGRAVITY.skills.targets(skill, _project(tmp_path))
    assert project.reads == (p / ".agents/skills",)
