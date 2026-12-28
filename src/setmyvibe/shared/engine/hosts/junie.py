from __future__ import annotations

import re
from pathlib import Path

from setmyvibe.contracts import (
    Env,
    Hook,
    HookEvent,
    InvalidInputError,
    JsonValue,
    McpServer,
    ResourceKind,
    ScopeKind,
    Transport,
)
from setmyvibe.shared.engine.hosts.base import Detect, Host, HostContext, Unsupported, UnsupportedHandler
from setmyvibe.shared.engine.hosts.encoding import (
    hook_group,
    resolve_literal_values,
    string_map,
    string_tuple,
    timeout_note,
)
from setmyvibe.shared.engine.hosts.handlers.hooks import DeclarativeHooks
from setmyvibe.shared.engine.hosts.handlers.instructions import MarkdownInstructions
from setmyvibe.shared.engine.hosts.handlers.mcp_file import McpInFile
from setmyvibe.shared.engine.hosts.handlers.scoped import ScopedHandler
from setmyvibe.shared.engine.hosts.handlers.settings import TypedSettings
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders
from setmyvibe.shared.engine.skill_syntax import SkillSyntax

# Sources:
# https://junie.jetbrains.com/docs/junie-cli-mcp-configuration.html
# https://junie.jetbrains.com/docs/agent-skills.html
# https://junie.jetbrains.com/docs/junie-cli-hooks.html
# https://junie.jetbrains.com/docs/guidelines-and-memory.html

NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
NAME = "Junie"

SKILL_SYNTAX = SkillSyntax(
    name_pattern=None,
    requires_description=False,
)


def root(env: Env) -> Path:
    return env.home / ".junie"


def _is_user(ctx: HostContext) -> bool:
    return ctx.scope.kind is ScopeKind.USER


def _mcp(ctx: HostContext) -> Path:
    return (root(ctx.env) if _is_user(ctx) else ctx.project / ".junie") / "mcp" / "mcp.json"


def encode(server: McpServer, ctx: HostContext) -> tuple[JsonValue, tuple[str, ...]]:
    notes = timeout_note(server, NAME)
    if server.cwd is not None:
        raise Unsupported("Junie has no cwd key for MCP servers")
    if not server.enabled:
        raise Unsupported("Junie cannot store a disabled server")
    if server.effective_transport is Transport.SSE:
        raise Unsupported("Junie has no SSE transport key")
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


_EVENTS = {
    HookEvent.SESSION_START: "SessionStart",
    HookEvent.USER_PROMPT_SUBMIT: "UserPromptSubmit",
    HookEvent.PRE_TOOL_USE: "PreToolUse",
    HookEvent.POST_TOOL_USE: "PostToolUse",
    HookEvent.STOP: "Stop",
    HookEvent.SESSION_END: "SessionEnd",
}


def _entry(hook: Hook, command: str, ctx: HostContext) -> JsonValue:
    return hook_group(hook, command)


_USER_HOOKS = DeclarativeHooks(
    file=lambda ctx: root(ctx.env) / "config.json",
    events=_EVENTS,
    entry=_entry,
    artifact_dir=lambda ctx: root(ctx.env) / "hooks",
)
_PROJECT_HOOKS = UnsupportedHandler(ResourceKind.HOOK, "Junie ignores project hooks by default")


def _skills(ctx: HostContext) -> Path:
    return ctx.env.home / ".agents" / "skills" if _is_user(ctx) else ctx.project / ".junie" / "skills"


def _instructions(ctx: HostContext) -> Path:
    return root(ctx.env) / "AGENTS.md" if _is_user(ctx) else ctx.project / "AGENTS.md"


def _write_roots(ctx: HostContext) -> tuple[Path, ...]:
    roots = [root(ctx.env), ctx.env.home / ".agents"]
    if not _is_user(ctx):
        roots.append(ctx.project)
    return tuple(roots)


def _files(ctx: HostContext) -> dict[str, Path]:
    files = {"mcp": _mcp(ctx)}
    if _is_user(ctx):
        files["hooks"] = root(ctx.env) / "config.json"
    return files


JUNIE = Host(
    id="junie",
    display_name=NAME,
    root=root,
    detect=Detect(executables=("junie",)),
    files=_files,
    mcp=McpInFile(_mcp, lambda name: ("mcpServers", name), encode, decode, NAME_RE, ("mcpServers",)),
    skills=SkillFolders(_skills, lambda ctx: (_skills(ctx),), syntax=SKILL_SYNTAX),
    hooks=ScopedHandler(ResourceKind.HOOK, lambda ctx: _USER_HOOKS if _is_user(ctx) else _PROJECT_HOOKS, _USER_HOOKS),
    instructions=MarkdownInstructions(file=_instructions, unsupported_reason="Junie has no instructions file"),
    settings=TypedSettings({}),
    write_roots=_write_roots,
    next_steps=lambda ctx: ("Start a new Junie session.",),
    fixtures_version="docs-2026-12",
)
