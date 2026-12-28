from __future__ import annotations

import re
from pathlib import Path

from setmyvibe.contracts import Env, InvalidInputError, JsonValue, McpServer, ResourceKind, ScopeKind, Transport
from setmyvibe.shared.engine.hosts.base import Detect, Host, HostContext, Unsupported, UnsupportedHandler
from setmyvibe.shared.engine.hosts.encoding import resolve_literal_values, string_map, string_tuple, timeout_note
from setmyvibe.shared.engine.hosts.handlers.instructions import MarkdownInstructions
from setmyvibe.shared.engine.hosts.handlers.mcp_file import McpInFile
from setmyvibe.shared.engine.hosts.handlers.scoped import ScopedHandler
from setmyvibe.shared.engine.hosts.handlers.settings import TypedSettings
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders
from setmyvibe.shared.engine.skill_syntax import DISABLE_MODEL_INVOCATION, SkillSyntax

# Sources:
# https://zed.dev/docs/ai/mcp
# https://zed.dev/docs/ai/skills
# https://zed.dev/docs/ai/instructions
# https://zed.dev/docs/configuring-zed

NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
NAME = "Zed"

SKILL_SYNTAX = SkillSyntax(
    spellings=(DISABLE_MODEL_INVOCATION,),
)


def root(env: Env) -> Path:
    if env.os == "windows":
        return env.roaming_appdata() / "Zed"
    if env.os == "linux":
        return (env.path_var("XDG_CONFIG_HOME") or env.home / ".config") / "zed"
    return env.home / ".config" / "zed"


def _is_user(ctx: HostContext) -> bool:
    return ctx.scope.kind is ScopeKind.USER


def _settings(ctx: HostContext) -> Path:
    return root(ctx.env) / "settings.json"


def encode(server: McpServer, ctx: HostContext) -> tuple[JsonValue, tuple[str, ...]]:
    notes = timeout_note(server, NAME)
    if server.cwd is not None:
        raise Unsupported("Zed has no cwd key for context servers")
    if not server.enabled:
        raise Unsupported("Zed cannot store a disabled context server")
    if server.effective_transport is Transport.SSE:
        raise Unsupported("Zed has no SSE transport key")
    value: dict[str, JsonValue]
    if server.effective_transport is Transport.STDIO:
        value = {"command": server.command}
        if server.args:
            value["args"] = list(server.args)
        if server.env:
            value["env"], found = resolve_literal_values(server.env, ctx, NAME)
            notes += found
    else:
        value = {"url": server.url}
        if server.headers:
            value["headers"], found = resolve_literal_values(server.headers, ctx, NAME)
            notes += found
    return value, notes


def decode(name: str, raw: JsonValue) -> McpServer | None:
    if not isinstance(raw, dict):
        return None
    try:
        if isinstance(raw.get("command"), str):
            return McpServer(
                name=name,
                command=str(raw["command"]),
                args=string_tuple(raw.get("args")),
                env=string_map(raw.get("env")),
            )
        if isinstance(raw.get("url"), str):
            return McpServer(name=name, url=str(raw["url"]), headers=string_map(raw.get("headers")))
    except InvalidInputError:
        return None
    return None


_USER_MCP = McpInFile(_settings, lambda name: ("context_servers", name), encode, decode, NAME_RE, ("context_servers",))
_PROJECT_MCP = UnsupportedHandler(ResourceKind.MCP, "Zed does not document context servers in project settings")


def _skills(ctx: HostContext) -> Path:
    return ctx.env.home / ".agents" / "skills" if _is_user(ctx) else ctx.project / ".agents" / "skills"


def _instructions(ctx: HostContext) -> Path:
    return root(ctx.env) / "AGENTS.md" if _is_user(ctx) else ctx.project / "AGENTS.md"


def _write_roots(ctx: HostContext) -> tuple[Path, ...]:
    roots = [root(ctx.env), ctx.env.home / ".agents"]
    if not _is_user(ctx):
        roots.append(ctx.project)
    return tuple(roots)


ZED = Host(
    id="zed",
    display_name=NAME,
    root=root,
    root_override="XDG_CONFIG_HOME",
    detect=Detect(executables=("zed", "zeditor")),
    files=lambda ctx: {"settings": _settings(ctx)} if _is_user(ctx) else {},
    mcp=ScopedHandler(ResourceKind.MCP, lambda ctx: _USER_MCP if _is_user(ctx) else _PROJECT_MCP, _USER_MCP),
    skills=SkillFolders(_skills, lambda ctx: (_skills(ctx),), syntax=SKILL_SYNTAX),
    hooks=UnsupportedHandler(ResourceKind.HOOK, "Zed has no agent hooks"),
    instructions=MarkdownInstructions(file=_instructions, unsupported_reason="Zed has no instructions file"),
    settings=TypedSettings({}),
    write_roots=_write_roots,
    next_steps=lambda ctx: ("Reload the Zed window.",),
    fixtures_version="docs-2026-12",
)
