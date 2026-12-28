from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import EnvRef, Hook, HookEvent, Instructions, McpServer, Operation, Scope, ScopeKind, Skill
from setmyvibe.shared.engine.hosts.base import Unsupported
from setmyvibe.shared.engine.hosts.cursor import CURSOR
from tests.fakes.ctx import make_ctx, make_env


def test_encode_without_type_and_env_ref_syntax(tmp_path: Path) -> None:
    ctx = make_ctx(CURSOR, tmp_path)
    (stdio,) = CURSOR.mcp.targets(McpServer(name="s", command="x", env={"T": EnvRef("T")}), ctx)
    assert stdio.value == {"command": "x", "env": {"T": "${env:T}"}}
    (http,) = CURSOR.mcp.targets(McpServer(name="h", url="https://x.invalid"), ctx)
    assert http.value == {"url": "https://x.invalid"}


def test_cwd_and_disabled_blocked(tmp_path: Path) -> None:
    ctx = make_ctx(CURSOR, tmp_path)
    with pytest.raises(Unsupported, match="no cwd key"):
        CURSOR.mcp.targets(McpServer(name="s", command="x", cwd="/w"), ctx)
    with pytest.raises(Unsupported, match="disabled"):
        CURSOR.mcp.targets(McpServer(name="s", command="x", enabled=False), ctx)


def test_hook_events_camel_case_and_version_pre_edit(tmp_path: Path) -> None:
    ctx = make_ctx(CURSOR, tmp_path)
    hook = Hook(id="h", event=HookEvent.USER_PROMPT_SUBMIT, command=("x",), matcher="m", timeout_seconds=5)
    (target,) = CURSOR.hooks.targets(hook, ctx)
    assert target.location.selector == ("hooks", "beforeSubmitPrompt")
    assert target.value == {"type": "command", "command": "x", "timeout": 5, "matcher": "m"}
    (pre,) = target.pre_edits
    assert pre.operation is Operation.SET_DEFAULT and pre.location.selector == ("version",) and pre.value == 1
    assert not CURSOR.hooks.supports(Hook(id="n", event=HookEvent.NOTIFICATION, command=("x",)), ctx).ok


def test_user_instructions_blocked_project_uses_agents_md(tmp_path: Path) -> None:
    instr = Instructions(id="i", content="x")
    with pytest.raises(Unsupported, match="Cursor user rules live in the Cursor settings"):
        CURSOR.instructions.targets(instr, make_ctx(CURSOR, tmp_path))
    project = Scope(kind=ScopeKind.PROJECT, project=tmp_path / "p")
    (target,) = CURSOR.instructions.targets(instr, make_ctx(CURSOR, tmp_path, scope=project))
    assert target.location.path == tmp_path / "p" / "AGENTS.md"


def test_skills_reads_four_roots(tmp_path: Path) -> None:
    (target,) = CURSOR.skills.targets(Skill(id="s", source=tmp_path / "src"), make_ctx(CURSOR, tmp_path))
    assert len(target.reads) == 4


def test_detection_install_paths_per_os(tmp_path: Path) -> None:
    assert CURSOR.detect.install_paths(make_env(tmp_path, os_name="darwin"))[0].name == "Cursor"
    assert CURSOR.detect.install_paths(make_env(tmp_path, os_name="windows"))[0].name == "Cursor.exe"
    assert [p.as_posix() for p in CURSOR.detect.install_paths(make_env(tmp_path))] == [
        "/usr/share/cursor/cursor",
        "/opt/Cursor/cursor",
    ]
    assert CURSOR.detect.version_executables == ("cursor-agent",)
