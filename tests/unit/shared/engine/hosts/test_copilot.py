from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import (
    EnvRef,
    Hook,
    HookEvent,
    Instructions,
    McpServer,
    Scope,
    ScopeKind,
    Skill,
    Transport,
    Vibe,
)
from setmyvibe.shared.engine.hosts.base import Unsupported
from setmyvibe.shared.engine.hosts.claude import CLAUDE
from setmyvibe.shared.engine.hosts.copilot import COPILOT, root
from tests.fakes.ctx import make_ctx, make_env
from tests.fakes.probe import FakeProbe
from tests.fakes.world import World


def _project(tmp_path: Path) -> Scope:
    return Scope(kind=ScopeKind.PROJECT, project=tmp_path / "proj")


def test_root_honors_copilot_home(tmp_path: Path) -> None:
    assert root(make_env(tmp_path)) == tmp_path / "home" / ".copilot"
    assert root(make_env(tmp_path, {"COPILOT_HOME": str(tmp_path / "c")})) == tmp_path / "c"


def test_encode_stdio_with_type(tmp_path: Path) -> None:
    (target,) = COPILOT.mcp.targets(
        McpServer(name="s", command="x", args=("a",), env={"L": "1"}), make_ctx(COPILOT, tmp_path)
    )
    assert target.value == {"type": "stdio", "command": "x", "args": ["a"], "env": {"L": "1"}}
    assert target.location.path == tmp_path / "home" / ".copilot" / "mcp-config.json"


def test_env_reference(tmp_path: Path) -> None:
    server = McpServer(name="s", command="x", env={"T": EnvRef("T")})
    remote = McpServer(name="h", url="https://x.invalid", headers={"T": EnvRef("T")})
    with pytest.raises(Unsupported, match="T is not set in the environment"):
        COPILOT.mcp.targets(server, make_ctx(COPILOT, tmp_path))
    ctx = make_ctx(COPILOT, tmp_path, vars={"T": "val"})
    (target,) = COPILOT.mcp.targets(server, ctx)
    assert isinstance(target.value, dict) and target.value["env"] == {"T": "val"}
    (found,) = COPILOT.mcp.targets(remote, ctx)
    assert isinstance(found.value, dict) and found.value["headers"] == {"T": "val"}
    assert any("inlined T from environment" in note for note in target.notes)
    with pytest.raises(Unsupported, match="refusing to inline T into a project file"):
        COPILOT.mcp.targets(server, make_ctx(COPILOT, tmp_path, scope=_project(tmp_path), vars={"T": "val"}))


def test_cwd_user_only(tmp_path: Path) -> None:
    server = McpServer(name="s", command="x", cwd="/w")
    (user,) = COPILOT.mcp.targets(server, make_ctx(COPILOT, tmp_path))
    assert user.value == {"type": "stdio", "command": "x", "cwd": "/w"}
    with pytest.raises(Unsupported, match="no working-directory field"):
        COPILOT.mcp.targets(server, make_ctx(COPILOT, tmp_path, scope=_project(tmp_path)))


def test_sse_user_only(tmp_path: Path) -> None:
    server = McpServer(name="s", url="https://x", transport=Transport.SSE)
    (user,) = COPILOT.mcp.targets(server, make_ctx(COPILOT, tmp_path))
    assert user.value == {"type": "sse", "url": "https://x"}
    with pytest.raises(Unsupported):
        COPILOT.mcp.targets(server, make_ctx(COPILOT, tmp_path, scope=_project(tmp_path)))


def test_hooks_blocked(tmp_path: Path) -> None:
    ctx = make_ctx(COPILOT, tmp_path)
    support = COPILOT.hooks.supports(Hook(id="h", event=HookEvent.STOP, command=("x",)), ctx)
    assert not support.ok and support.reason == "Copilot hook event names are not confirmed"


def test_skills_roots(tmp_path: Path) -> None:
    skill = Skill(id="s", source=tmp_path / "src")
    (user,) = COPILOT.skills.targets(skill, make_ctx(COPILOT, tmp_path))
    assert user.location.path == tmp_path / "home" / ".copilot" / "skills" / "s"
    (project,) = COPILOT.skills.targets(skill, make_ctx(COPILOT, tmp_path, scope=_project(tmp_path)))
    assert project.location.path == tmp_path / "proj" / ".github" / "skills" / "s"


def test_project_mcp_json_shared_with_claude(tmp_path: Path) -> None:
    world = World([CLAUDE, COPILOT], probe=FakeProbe(executables={"claude"}))
    scope = _project(tmp_path)
    shared = world.plan(Vibe(owner="o", resources=(McpServer(name="s", command="x", env={"L": "1"}),)), scope=scope)
    assert len(shared.changes) == 1 and shared.changes[0].host_ids == ("claude", "copilot")
    with_ref = world.plan(
        Vibe(owner="o", resources=(McpServer(name="s", command="x", env={"T": EnvRef("T")}),)), scope=scope
    )
    statuses = {c.host_ids[0]: c.status.value for c in with_ref.changes}
    assert statuses == {"claude": "create", "copilot": "blocked"}


def test_user_instructions_file(tmp_path: Path) -> None:
    rules = Instructions(id="i", content="x")
    (user,) = COPILOT.instructions.targets(rules, make_ctx(COPILOT, tmp_path))
    assert user.location.path == tmp_path / "home" / ".copilot" / "copilot-instructions.md"
    moved = make_ctx(COPILOT, tmp_path, vars={"COPILOT_HOME": str(tmp_path / "c")})
    assert COPILOT.instructions.targets(rules, moved)[0].location.path == tmp_path / "c" / "copilot-instructions.md"
    (project,) = COPILOT.instructions.targets(rules, make_ctx(COPILOT, tmp_path, scope=_project(tmp_path)))
    assert project.location.path == tmp_path / "proj" / "AGENTS.md"
