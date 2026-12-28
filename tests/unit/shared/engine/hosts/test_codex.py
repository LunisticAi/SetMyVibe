from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import EnvRef, Hook, HookEvent, McpServer, Scope, ScopeKind, Skill, Transport
from setmyvibe.shared.engine.hosts.base import Unsupported
from setmyvibe.shared.engine.hosts.codex import CODEX, root
from tests.fakes.ctx import make_ctx, make_env


def test_root_honors_codex_home(tmp_path: Path) -> None:
    assert root(make_env(tmp_path)) == tmp_path / "home" / ".codex"
    assert root(make_env(tmp_path, {"CODEX_HOME": str(tmp_path / "c")})) == tmp_path / "c"


def test_encode_stdio_with_env_vars(tmp_path: Path) -> None:
    ctx = make_ctx(CODEX, tmp_path)
    server = McpServer(name="s", command="srv", args=("a",), cwd="/w", env={"LOG": "info", "TOKEN": EnvRef("TOKEN")})
    (target,) = CODEX.mcp.targets(server, ctx)
    assert target.value == {
        "command": "srv",
        "args": ["a"],
        "env": {"LOG": "info"},
        "env_vars": ["TOKEN"],
        "cwd": "/w",
    }
    assert target.location.selector == ("mcp_servers", "s")


def test_env_ref_with_other_name_blocked(tmp_path: Path) -> None:
    ctx = make_ctx(CODEX, tmp_path)
    with pytest.raises(Unsupported, match="only by their own name"):
        CODEX.mcp.targets(McpServer(name="s", command="x", env={"A": EnvRef("B")}), ctx)


def test_startup_timeout_sec(tmp_path: Path) -> None:
    (target,) = CODEX.mcp.targets(
        McpServer(name="s", command="x", startup_timeout_seconds=120), make_ctx(CODEX, tmp_path)
    )
    assert target.value == {"command": "x", "startup_timeout_sec": 120}


def test_http_headers_and_env_http_headers(tmp_path: Path) -> None:
    server = McpServer(name="h", url="https://x.invalid", headers={"X-A": "1", "Authorization": EnvRef("TOK")})
    (target,) = CODEX.mcp.targets(server, make_ctx(CODEX, tmp_path))
    assert target.value == {
        "url": "https://x.invalid",
        "http_headers": {"X-A": "1"},
        "env_http_headers": {"Authorization": "TOK"},
    }


def test_sse_and_disabled_blocked(tmp_path: Path) -> None:
    ctx = make_ctx(CODEX, tmp_path)
    with pytest.raises(Unsupported, match="stdio and streamable HTTP only"):
        CODEX.mcp.targets(McpServer(name="s", url="https://x", transport=Transport.SSE), ctx)
    with pytest.raises(Unsupported, match="cannot store a disabled"):
        CODEX.mcp.targets(McpServer(name="s", command="x", enabled=False), ctx)


def test_skills_use_agents_folder(tmp_path: Path) -> None:
    (target,) = CODEX.skills.targets(Skill(id="s", source=tmp_path / "src"), make_ctx(CODEX, tmp_path))
    assert target.location.path == tmp_path / "home" / ".agents" / "skills" / "s"


def test_notification_event_blocked(tmp_path: Path) -> None:
    ctx = make_ctx(CODEX, tmp_path)
    hook = Hook(id="h", event=HookEvent.NOTIFICATION, command=("x",))
    assert not CODEX.hooks.supports(hook, ctx).ok


def test_project_next_step_mentions_trust(tmp_path: Path) -> None:
    project = Scope(kind=ScopeKind.PROJECT, project=tmp_path / "p")
    assert any("Trust the project" in s for s in CODEX.next_steps(make_ctx(CODEX, tmp_path, scope=project)))
    assert CODEX.next_steps(make_ctx(CODEX, tmp_path)) == ("Restart Codex.",)


def test_decode_both_forms() -> None:
    stdio = CODEX.mcp.decode("s", {"command": "x", "env": {"A": "1"}, "env_vars": ["TOKEN"], "startup_timeout_sec": 20})
    assert stdio == McpServer(
        name="s", command="x", env={"A": "1", "TOKEN": EnvRef("TOKEN")}, startup_timeout_seconds=20
    )
    http = CODEX.mcp.decode("h", {"url": "https://x", "env_http_headers": {"A": "B"}})
    assert http == McpServer(name="h", url="https://x", headers={"A": EnvRef("B")})


def test_hook_change_notes_trust(tmp_path: Path) -> None:
    hook = Hook(id="h", event=HookEvent.STOP, command=("x",))
    for scope in (Scope(kind=ScopeKind.USER), Scope(kind=ScopeKind.PROJECT, project=tmp_path / "p")):
        ctx = make_ctx(CODEX, tmp_path, scope=scope)
        (target,) = CODEX.hooks.targets(hook, ctx)
        assert target.notes == ("Codex skips a new or changed hook until you trust it in Codex",)
