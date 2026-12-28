from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

from setmyvibe.contracts import (
    USER,
    Artifact,
    Env,
    Hook,
    HookEvent,
    Instructions,
    McpServer,
    Resource,
    ResourceKind,
    Scope,
    ScopeKind,
    Skill,
)
from setmyvibe.shared.engine.hosts.base import Host, HostContext, Unsupported, Verification
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders

# Synthetic paths, absolute on every platform (a bare "/home/user" has no drive on Windows).
_HOME = Path(os.path.abspath("/home/user"))
_PROJECT = _HOME / "project"


class _SyntheticProbe:
    def which(self, name: str) -> Path | None:
        return _HOME / "bin" / name

    def running(self, name: str) -> bool:
        return False

    def exists(self, path: Path) -> bool:
        return False

    def version(self, executable: Path, args: tuple[str, ...]) -> str | None:
        return None


def _context(host: Host, scope: Scope) -> HostContext:
    env = Env(os="linux", home=_HOME, vars={}, cwd=_HOME)
    return HostContext(host=host, env=env, scope=scope, owner="sample", root=host.root(env), probe=_SyntheticProbe())


def _show(folder: Path) -> str:
    return "~/" + folder.relative_to(_HOME).as_posix() if folder.is_relative_to(_HOME) else folder.as_posix()


def _skill_folders(host: Host) -> str:
    handler = host.handler(ResourceKind.SKILL)
    if not isinstance(handler, SkillFolders):
        return "no"
    ctx = _context(host, USER)
    write = handler.write_root(ctx)
    shown = [_show(folder) for folder in (write, *handler.read_roots(ctx))]
    others = [folder for folder in dict.fromkeys(shown[1:]) if folder != shown[0]]
    return shown[0] + ("; also reads " + ", ".join(others) if others else "")


def _skill_features(host: Host) -> str:
    handler = host.handler(ResourceKind.SKILL)
    if not isinstance(handler, SkillFolders):
        return "no"
    return ", ".join(feature.value for feature in handler.syntax.features()) or "standard"


def _cell(host: Host, resource: Resource, scope: Scope) -> str:
    ctx = _context(host, scope)
    from setmyvibe.contracts import resource_kind

    handler = host.handler(resource_kind(resource))
    try:
        support = handler.supports(resource, ctx)
        if not support.ok:
            return f"no: {support.reason}"
        handler.targets(resource, ctx)
    except Unsupported as exc:
        return f"no: {exc.reason}"
    return "yes"


def _verified(host: Host) -> str:
    parts: list[str] = []
    for level in (Verification.AGENT, Verification.SCHEMA):
        kinds = sorted(kind.value for kind, value in host.verified.items() if value is level)
        if kinds:
            parts.append(f"{level.value}: {', '.join(kinds)}")
    return "; ".join(parts) or "docs only"


def render_host_matrix(hosts: Sequence[Host]) -> str:
    project = Scope(kind=ScopeKind.PROJECT, project=_PROJECT)
    mcp = McpServer(name="sample", command="sample-server", args=("--flag",), env={"LEVEL": "info"})
    skill = Skill(id="sample", source=_HOME / "sample-skill")
    instructions = Instructions(id="sample", content="Sample.")
    header = (
        "| Host | MCP (user) | MCP (project) | Skills | Skill folders (user) | Skill features | Hooks "
        "| Instructions (user) "
        "| Instructions (project) | Root override | Verified |"
    )
    lines = [header, "|" + " --- |" * 11]
    for host in hosts:
        hook = Hook(
            id="sample",
            event=HookEvent.USER_PROMPT_SUBMIT,
            command=("echo", "sample"),
            artifacts={
                "*": Artifact(filename="sample.py", content=b""),
                host.id: Artifact(filename="sample.ts", content=b""),
            },
        )
        cells = [
            _cell(host, mcp, USER),
            _cell(host, mcp, project),
            _cell(host, skill, USER),
            _skill_folders(host),
            _skill_features(host),
            _cell(host, hook, USER),
            _cell(host, instructions, USER),
            _cell(host, instructions, project),
            host.root_override or "no",
            _verified(host),
        ]
        escaped = [c.replace("|", "\\|") for c in cells]
        lines.append(f"| {host.id} | " + " | ".join(escaped) + " |")
    return "\n".join(lines) + "\n"
