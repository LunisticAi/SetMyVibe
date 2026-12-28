from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import Artifact, EnvRef, Hook, HookEvent, McpServer, Scope, ScopeKind, Skill, Transport
from setmyvibe.shared.engine.hosts.base import Unsupported
from setmyvibe.shared.engine.hosts.pi import PI, root
from tests.fakes.ctx import make_ctx, make_env


def test_root_honors_pi_coding_agent_dir(tmp_path: Path) -> None:
    assert root(make_env(tmp_path)) == tmp_path / "home" / ".pi" / "agent"
    assert root(make_env(tmp_path, {"PI_CODING_AGENT_DIR": str(tmp_path / "a")})) == tmp_path / "a"


def test_encode_stdio_and_http(tmp_path: Path) -> None:
    ctx = make_ctx(PI, tmp_path)
    (stdio,) = PI.mcp.targets(McpServer(name="s", command="x", args=("a",), env={"T": EnvRef("T")}), ctx)
    assert stdio.value == {"command": "x", "args": ["a"], "env": {"T": "${T}"}}
    (http,) = PI.mcp.targets(McpServer(name="h", url="https://x.invalid", headers={"A": "1"}), ctx)
    assert http.value == {"type": "http", "url": "https://x.invalid", "headers": {"A": "1"}}


def test_sse_blocked(tmp_path: Path) -> None:
    with pytest.raises(Unsupported, match="Pi rejects legacy SSE"):
        PI.mcp.targets(McpServer(name="s", url="https://x", transport=Transport.SSE), make_ctx(PI, tmp_path))


def test_host_options_exposure(tmp_path: Path) -> None:
    server = McpServer(name="s", command="x", host_options={"pi": {"exposure": "direct"}})
    (target,) = PI.mcp.targets(server, make_ctx(PI, tmp_path))
    assert target.value == {"command": "x", "exposure": "direct"}


def test_startup_timeout_dropped(tmp_path: Path) -> None:
    (target,) = PI.mcp.targets(McpServer(name="s", command="x", startup_timeout_seconds=9), make_ctx(PI, tmp_path))
    assert target.notes == ("Pi ignores startup_timeout_seconds (it has only a per-request timeout)",)


def test_skills_reads(tmp_path: Path) -> None:
    (target,) = PI.skills.targets(Skill(id="s", source=tmp_path / "src"), make_ctx(PI, tmp_path))
    assert target.reads == (
        tmp_path / "home" / ".pi" / "agent" / "skills",
        tmp_path / "home" / ".agents" / "skills",
    )


def test_extension_hook_path(tmp_path: Path) -> None:
    hook = Hook(id="h", event=HookEvent.STOP, artifacts={"pi": Artifact(filename="e.ts", content=b"x")})
    (target,) = PI.hooks.targets(hook, make_ctx(PI, tmp_path))
    assert target.location.path == tmp_path / "home" / ".pi" / "agent" / "extensions" / "o-h.ts"


def test_project_next_step_mentions_trust(tmp_path: Path) -> None:
    project = Scope(kind=ScopeKind.PROJECT, project=tmp_path / "p")
    steps = PI.next_steps(make_ctx(PI, tmp_path, scope=project))
    assert steps[0] == "Run /reload in Pi." and "Trust the project in Pi" in steps[1]


def test_hook_without_artifact_reason(tmp_path: Path) -> None:
    with pytest.raises(Unsupported, match="Pi hooks need a Pi extension artifact"):
        PI.hooks.targets(Hook(id="h", event=HookEvent.STOP, command=("x",)), make_ctx(PI, tmp_path))
