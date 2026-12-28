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
from setmyvibe.shared.engine.hosts.base import Detect, Host, HostContext, Unsupported, Verification
from setmyvibe.shared.engine.hosts.encoding import (
    hook_group,
    resolve_literal_values,
    string_map,
    string_tuple,
    timeout_note,
)
from setmyvibe.shared.engine.hosts.handlers.hooks import NamedHooks
from setmyvibe.shared.engine.hosts.handlers.instructions import MarkdownInstructions
from setmyvibe.shared.engine.hosts.handlers.mcp_file import McpInFile
from setmyvibe.shared.engine.hosts.handlers.settings import TypedSettings
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders
from setmyvibe.shared.engine.skill_syntax import SkillSyntax

# Sources:
# https://antigravity.google/docs/mcp/
# https://antigravity.google/docs/hooks
# https://antigravity.google/docs/skills
# https://antigravity.google/docs/rules
# https://antigravity.google/docs/settings/

NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
NAME = "Antigravity"

SKILL_SYNTAX = SkillSyntax(
    name_pattern=None,
    description_max=None,
)


def root(env: Env) -> Path:
    return env.home / ".gemini"


def _is_user(ctx: HostContext) -> bool:
    return ctx.scope.kind is ScopeKind.USER


def _config(ctx: HostContext) -> Path:
    return root(ctx.env) / "config" if _is_user(ctx) else ctx.project / ".agents"


def _mcp(ctx: HostContext) -> Path:
    return _config(ctx) / "mcp_config.json"


def _hooks_file(ctx: HostContext) -> Path:
    return _config(ctx) / "hooks.json"


def encode(server: McpServer, ctx: HostContext) -> tuple[JsonValue, tuple[str, ...]]:
    notes = timeout_note(server, NAME)
    transport = server.effective_transport
    if transport is Transport.SSE:
        raise Unsupported("Antigravity supports only Streamable HTTP servers")
    value: dict[str, JsonValue]
    if transport is Transport.STDIO:
        value = {"command": server.command}
        if server.args:
            value["args"] = list(server.args)
        if server.env:
            value["env"], found = resolve_literal_values(server.env, ctx, NAME)
            notes += found
        if server.cwd is not None:
            value["cwd"] = server.cwd
    else:
        value = {"serverUrl": server.url}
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
            cwd = raw.get("cwd")
            return McpServer(
                name=name,
                command=str(raw["command"]),
                args=string_tuple(raw.get("args")),
                cwd=cwd if isinstance(cwd, str) else None,
                env=string_map(raw.get("env")),
                enabled=enabled,
            )
        url = raw.get("serverUrl")
        if not isinstance(url, str):
            url = raw.get("url")
        if isinstance(url, str):
            return McpServer(name=name, url=url, headers=string_map(raw.get("headers")), enabled=enabled)
    except InvalidInputError:
        return None
    return None


_EVENTS = {
    HookEvent.SESSION_START: "SessionStart",
    HookEvent.PRE_TOOL_USE: "PreToolUse",
    HookEvent.POST_TOOL_USE: "PostToolUse",
    HookEvent.STOP: "Stop",
}
_TOOL_EVENTS = (HookEvent.PRE_TOOL_USE, HookEvent.POST_TOOL_USE)


def _entry(hook: Hook, command: str, ctx: HostContext) -> JsonValue:
    if hook.event in _TOOL_EVENTS:
        return hook_group(hook, command)
    if hook.matcher is not None:
        raise Unsupported(f"Antigravity ignores a matcher on {_EVENTS[hook.event]}")
    value: dict[str, JsonValue] = {"type": "command", "command": command}
    if hook.timeout_seconds is not None:
        value["timeout"] = hook.timeout_seconds
    return value


def _skills(ctx: HostContext) -> Path:
    return _config(ctx) / "skills"


def _skill_reads(ctx: HostContext) -> tuple[Path, ...]:
    if _is_user(ctx):
        return (_skills(ctx), ctx.env.home / ".agents" / "skills")
    return (_skills(ctx),)


def _instructions(ctx: HostContext) -> Path:
    return _config(ctx) / "AGENTS.md" if _is_user(ctx) else ctx.project / "AGENTS.md"


def _write_roots(ctx: HostContext) -> tuple[Path, ...]:
    roots = [root(ctx.env)]
    if not _is_user(ctx):
        roots.append(ctx.project)
    return tuple(roots)


ANTIGRAVITY = Host(
    id="antigravity",
    display_name=NAME,
    root=root,
    detect=Detect(executables=("agy", "antigravity"), version_executables=("agy",)),
    files=lambda ctx: {"mcp": _mcp(ctx), "hooks": _hooks_file(ctx)},
    mcp=McpInFile(_mcp, lambda name: ("mcpServers", name), encode, decode, NAME_RE, ("mcpServers",)),
    skills=SkillFolders(_skills, _skill_reads, syntax=SKILL_SYNTAX, allows_symlinks=False),
    hooks=NamedHooks(file=_hooks_file, events=_EVENTS, entry=_entry, artifact_dir=lambda ctx: _config(ctx) / "hooks"),
    instructions=MarkdownInstructions(file=_instructions, unsupported_reason="Antigravity has no instructions file"),
    settings=TypedSettings({}),
    write_roots=_write_roots,
    next_steps=lambda ctx: ("Restart Antigravity or start a new agy session.",),
    fixtures_version="docs-2026-12",
    verified={
        ResourceKind.MCP: Verification.AGENT,
    },
)
