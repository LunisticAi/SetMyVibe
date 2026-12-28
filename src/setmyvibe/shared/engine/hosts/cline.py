from __future__ import annotations

import re
from pathlib import Path

from setmyvibe.contracts import Env, InvalidInputError, JsonValue, McpServer, ResourceKind, ScopeKind, Transport
from setmyvibe.shared.engine.hosts.base import Detect, Host, HostContext, Unsupported, UnsupportedHandler, Verification
from setmyvibe.shared.engine.hosts.encoding import resolve_literal_values, string_map, string_tuple, timeout_note
from setmyvibe.shared.engine.hosts.handlers.instructions import MarkdownInstructions
from setmyvibe.shared.engine.hosts.handlers.mcp_file import McpInFile
from setmyvibe.shared.engine.hosts.handlers.scoped import ScopedHandler
from setmyvibe.shared.engine.hosts.handlers.settings import TypedSettings
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders
from setmyvibe.shared.engine.skill_syntax import SkillSyntax

# Sources:
# https://docs.cline.bot/mcp/mcp-overview.md
# https://docs.cline.bot/getting-started/config.md
# https://docs.cline.bot/cli/cli-reference.md
# https://docs.cline.bot/customization/skills
# https://docs.cline.bot/customization/cline-rules

NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
NAME = "Cline CLI"

SKILL_SYNTAX = SkillSyntax(
    name_pattern=None,
)


def root(env: Env) -> Path:
    return env.home / ".cline"


def _is_user(ctx: HostContext) -> bool:
    return ctx.scope.kind is ScopeKind.USER


def _mcp(ctx: HostContext) -> Path:
    return root(ctx.env) / "data" / "settings" / "cline_mcp_settings.json"


def encode(server: McpServer, ctx: HostContext) -> tuple[JsonValue, tuple[str, ...]]:
    notes = timeout_note(server, NAME)
    if server.cwd is not None:
        raise Unsupported("Cline has no cwd key for MCP servers")
    transport = server.effective_transport
    value: dict[str, JsonValue]
    if transport is Transport.STDIO:
        value = {"command": server.command}
        if server.args:
            value["args"] = list(server.args)
        if server.env:
            value["env"], found = resolve_literal_values(server.env, ctx, NAME)
            notes += found
    else:
        value = {"type": "sse" if transport is Transport.SSE else "streamableHttp", "url": server.url}
        if server.headers:
            value["headers"], found = resolve_literal_values(server.headers, ctx, NAME)
            notes += found
    if not server.enabled:
        value["disabled"] = True
    return value, notes


def decode(name: str, raw: JsonValue) -> McpServer | None:
    if not isinstance(raw, dict):
        return None
    enabled = raw.get("disabled") is not True
    try:
        if isinstance(raw.get("command"), str):
            return McpServer(
                name=name,
                command=str(raw["command"]),
                args=string_tuple(raw.get("args")),
                env=string_map(raw.get("env")),
                enabled=enabled,
            )
        if isinstance(raw.get("url"), str):
            return McpServer(
                name=name,
                url=str(raw["url"]),
                headers=string_map(raw.get("headers")),
                transport=None if raw.get("type") == "streamableHttp" else Transport.SSE,
                enabled=enabled,
            )
    except InvalidInputError:
        return None
    return None


_USER_MCP = McpInFile(_mcp, lambda name: ("mcpServers", name), encode, decode, NAME_RE, ("mcpServers",))
_PROJECT_MCP = UnsupportedHandler(ResourceKind.MCP, "Cline has no project MCP file")


def _skills(ctx: HostContext) -> Path:
    return ctx.env.home / ".agents" / "skills" if _is_user(ctx) else ctx.project / ".agents" / "skills"


def _instructions(ctx: HostContext) -> Path:
    return ctx.env.home / ".agents" / "AGENTS.md" if _is_user(ctx) else ctx.project / "AGENTS.md"


def _write_roots(ctx: HostContext) -> tuple[Path, ...]:
    roots = [root(ctx.env), ctx.env.home / ".agents"]
    if not _is_user(ctx):
        roots.append(ctx.project)
    return tuple(roots)


CLINE = Host(
    id="cline",
    display_name=NAME,
    root=root,
    detect=Detect(executables=("cline",)),
    files=lambda ctx: {"mcp": _mcp(ctx)} if _is_user(ctx) else {},
    mcp=ScopedHandler(ResourceKind.MCP, lambda ctx: _USER_MCP if _is_user(ctx) else _PROJECT_MCP, _USER_MCP),
    skills=SkillFolders(_skills, lambda ctx: (_skills(ctx),), syntax=SKILL_SYNTAX),
    hooks=UnsupportedHandler(
        ResourceKind.HOOK, "Cline hooks are one executable file per event, so two owners cannot share an event"
    ),
    instructions=MarkdownInstructions(file=_instructions, unsupported_reason="Cline has no instructions file"),
    settings=TypedSettings({}),
    write_roots=_write_roots,
    next_steps=lambda ctx: ("Start a new cline session.",),
    fixtures_version="docs-2026-12",
    verified={
        ResourceKind.MCP: Verification.AGENT,
    },
)
