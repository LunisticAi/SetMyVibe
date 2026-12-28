from __future__ import annotations

import re
from pathlib import Path

from setmyvibe.contracts import Env, InvalidInputError, JsonValue, McpServer, ResourceKind, ScopeKind, Transport
from setmyvibe.shared.engine.hosts.base import Detect, Host, HostContext, Unsupported, Verification
from setmyvibe.shared.engine.hosts.encoding import env_name_if_reference, render_values, timeout_note
from setmyvibe.shared.engine.hosts.handlers.hooks import ArtifactHooks
from setmyvibe.shared.engine.hosts.handlers.instructions import MarkdownInstructions
from setmyvibe.shared.engine.hosts.handlers.mcp_file import McpInFile
from setmyvibe.shared.engine.hosts.handlers.settings import TypedSettings
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders
from setmyvibe.shared.engine.skill_syntax import DISABLE_MODEL_INVOCATION, SkillSyntax

# Sources:
# https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/skills.md

NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
NAME = "Pi"

SKILL_SYNTAX = SkillSyntax(
    spellings=(DISABLE_MODEL_INVOCATION,),
)


def root(env: Env) -> Path:
    return env.path_var("PI_CODING_AGENT_DIR") or env.home / ".pi" / "agent"


def _is_user(ctx: HostContext) -> bool:
    return ctx.scope.kind is ScopeKind.USER


def _mcp(ctx: HostContext) -> Path:
    return root(ctx.env) / "mcp.json" if _is_user(ctx) else ctx.project / ".pi" / "mcp.json"


def _ref(name: str) -> str:
    return "${" + name + "}"


def encode(server: McpServer, ctx: HostContext) -> tuple[JsonValue, tuple[str, ...]]:
    transport = server.effective_transport
    if transport is Transport.SSE:
        raise Unsupported("Pi rejects legacy SSE")
    notes = timeout_note(server, NAME, "it has only a per-request timeout")
    value: dict[str, JsonValue]
    if transport is Transport.STDIO:
        value = {"command": server.command}
        if server.args:
            value["args"] = list(server.args)
        if server.env:
            value["env"] = render_values(server.env, _ref)
        if server.cwd is not None:
            value["cwd"] = server.cwd
    else:
        value = {"type": "http", "url": server.url}
        if server.headers:
            value["headers"] = render_values(server.headers, _ref)
    if not server.enabled:
        value["enabled"] = False
    return value, notes


def decode(name: str, raw: JsonValue) -> McpServer | None:
    if not isinstance(raw, dict):
        return None
    try:
        if isinstance(raw.get("command"), str):
            env = raw.get("env", {})
            args = raw.get("args", [])
            cwd = raw.get("cwd")
            return McpServer(
                name=name,
                command=str(raw["command"]),
                args=tuple(str(a) for a in args) if isinstance(args, list) else (),
                cwd=cwd if isinstance(cwd, str) else None,
                env={k: env_name_if_reference(str(v), "${", "}") for k, v in env.items()}
                if isinstance(env, dict)
                else {},
                enabled=raw.get("enabled") is not False,
            )
        if isinstance(raw.get("url"), str):
            headers = raw.get("headers", {})
            return McpServer(
                name=name,
                url=str(raw["url"]),
                headers={k: env_name_if_reference(str(v), "${", "}") for k, v in headers.items()}
                if isinstance(headers, dict)
                else {},
                enabled=raw.get("enabled") is not False,
            )
    except InvalidInputError:
        return None
    return None


def _skills_write(ctx: HostContext) -> Path:
    return ctx.env.home / ".agents" / "skills" if _is_user(ctx) else ctx.project / ".agents" / "skills"


def _skills_reads(ctx: HostContext) -> tuple[Path, ...]:
    if _is_user(ctx):
        return (root(ctx.env) / "skills", ctx.env.home / ".agents" / "skills")
    return (ctx.project / ".pi" / "skills", ctx.project / ".agents" / "skills")


def _next_steps(ctx: HostContext) -> tuple[str, ...]:
    steps = ["Run /reload in Pi."]
    if not _is_user(ctx):
        steps.append("Trust the project in Pi: Pi loads .pi/ files only in trusted projects.")
    return tuple(steps)


def _write_roots(ctx: HostContext) -> tuple[Path, ...]:
    roots = [root(ctx.env), ctx.env.home / ".agents"]
    if not _is_user(ctx):
        roots.append(ctx.project)
    return tuple(roots)


PI = Host(
    id="pi",
    display_name=NAME,
    root=root,
    root_override="PI_CODING_AGENT_DIR",
    detect=Detect(executables=("pi",)),
    files=lambda ctx: {
        "settings": root(ctx.env) / "settings.json" if _is_user(ctx) else ctx.project / ".pi" / "settings.json",
        "mcp": _mcp(ctx),
    },
    mcp=McpInFile(_mcp, lambda name: ("mcpServers", name), encode, decode, NAME_RE, ("mcpServers",)),
    skills=SkillFolders(_skills_write, _skills_reads, syntax=SKILL_SYNTAX),
    hooks=ArtifactHooks(
        directory=lambda ctx: root(ctx.env) / "extensions" if _is_user(ctx) else ctx.project / ".pi" / "extensions",
        what="a Pi extension",
    ),
    instructions=MarkdownInstructions(
        file=lambda ctx: root(ctx.env) / "AGENTS.md" if _is_user(ctx) else ctx.project / "AGENTS.md",
        unsupported_reason="Pi has no instructions file",
    ),
    settings=TypedSettings({}),
    write_roots=_write_roots,
    next_steps=_next_steps,
    fixtures_version="1.5.2",
    verified={
        ResourceKind.MCP: Verification.AGENT,
        ResourceKind.HOOK: Verification.AGENT,
    },
)
