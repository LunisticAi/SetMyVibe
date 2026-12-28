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
from setmyvibe.shared.engine.hosts.handlers.hooks import DeclarativeHooks
from setmyvibe.shared.engine.hosts.handlers.instructions import MarkdownInstructions
from setmyvibe.shared.engine.hosts.handlers.mcp_file import McpInFile
from setmyvibe.shared.engine.hosts.handlers.scoped import ScopedHandler
from setmyvibe.shared.engine.hosts.handlers.settings import TypedSettings
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders
from setmyvibe.shared.engine.skill_syntax import (
    ALLOWED_TOOLS,
    ARGUMENT_HINT,
    FrontmatterKey,
    SkillFeature,
    SkillSyntax,
    Spelling,
)

# Sources:
# https://docs.devin.ai/cli/extensibility/skills/creating-skills.md
# https://docs.devin.ai/cli/extensibility/mcp/configuration
# https://docs.devin.ai/desktop/cascade/mcp
# https://docs.devin.ai/desktop/cascade/hooks
# https://docs.devin.ai/cli/extensibility/hooks/overview.md
# https://docs.devin.ai/desktop/cascade/skills
# https://docs.devin.ai/desktop/cascade/agents-md

NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
NAME = "Devin (Windsurf)"

DEVIN_MANUAL_ONLY = Spelling(SkillFeature.MANUAL_ONLY, FrontmatterKey("triggers"), ("user",))
DEVIN_USER_HIDDEN = Spelling(SkillFeature.USER_HIDDEN, FrontmatterKey("triggers"), ("model",))
DEVIN_SUBAGENT = Spelling(SkillFeature.FORK_CONTEXT, FrontmatterKey("subagent"), True)
SKILL_SYNTAX = SkillSyntax(
    spellings=(DEVIN_MANUAL_ONLY, DEVIN_USER_HIDDEN, DEVIN_SUBAGENT, ARGUMENT_HINT, ALLOWED_TOOLS),
    requires_description=False,
)


def root(env: Env) -> Path:
    if env.os == "windows":
        return env.roaming_appdata() / "devin"
    return env.home / ".config" / "devin"


def _is_user(ctx: HostContext) -> bool:
    return ctx.scope.kind is ScopeKind.USER


def _mcp(ctx: HostContext) -> Path:
    return root(ctx.env) / "mcp_config.json" if _is_user(ctx) else ctx.project / ".devin" / "mcp_config.json"


def encode(server: McpServer, ctx: HostContext) -> tuple[JsonValue, tuple[str, ...]]:
    notes = timeout_note(server, NAME)
    if server.cwd is not None:
        raise Unsupported("Devin has no cwd key for MCP servers")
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
        value = {"url": server.url, "transport": "sse" if transport is Transport.SSE else "http"}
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
                transport=Transport.SSE if raw.get("transport") == "sse" else None,
                enabled=enabled,
            )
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


_PROJECT_HOOKS = DeclarativeHooks(
    file=lambda ctx: ctx.project / ".devin" / "hooks.v1.json",
    root=(),
    events=_EVENTS,
    entry=_entry,
    artifact_dir=lambda ctx: ctx.project / ".devin" / "hooks",
)
_USER_HOOKS = DeclarativeHooks(
    file=lambda ctx: root(ctx.env) / "config.json",
    events=_EVENTS,
    entry=_entry,
    artifact_dir=lambda ctx: root(ctx.env) / "hooks",
)


def _skills(ctx: HostContext) -> Path:
    return ctx.env.home / ".agents" / "skills" if _is_user(ctx) else ctx.project / ".agents" / "skills"


# Devin also lists the skills of other agent folders (measured with `devin skills list`).
_USER_SKILL_FOLDERS = (".codeium/windsurf", ".claude", ".copilot", ".kiro", ".cursor", ".codex")
_PROJECT_SKILL_FOLDERS = (".devin", ".windsurf", ".claude", ".github", ".kiro", ".cursor", ".codex")


def _skill_reads(ctx: HostContext) -> tuple[Path, ...]:
    if _is_user(ctx):
        others = tuple(ctx.env.home / folder / "skills" for folder in _USER_SKILL_FOLDERS)
        return (_skills(ctx), root(ctx.env) / "skills", *others)
    return (_skills(ctx), *(ctx.project / folder / "skills" for folder in _PROJECT_SKILL_FOLDERS))


def _instructions(ctx: HostContext) -> Path | None:
    return None if _is_user(ctx) else ctx.project / "AGENTS.md"


def _write_roots(ctx: HostContext) -> tuple[Path, ...]:
    roots = [root(ctx.env), ctx.env.home / ".agents"]
    if not _is_user(ctx):
        roots.append(ctx.project)
    return tuple(roots)


def _files(ctx: HostContext) -> dict[str, Path]:
    files = {"mcp": _mcp(ctx)}
    files["hooks"] = root(ctx.env) / "config.json" if _is_user(ctx) else ctx.project / ".devin" / "hooks.v1.json"
    return files


DEVIN = Host(
    id="devin",
    display_name=NAME,
    root=root,
    detect=Detect(executables=("devin", "windsurf"), version_executables=("devin",)),
    files=_files,
    mcp=McpInFile(_mcp, lambda name: ("mcpServers", name), encode, decode, NAME_RE, ("mcpServers",)),
    skills=SkillFolders(_skills, _skill_reads, syntax=SKILL_SYNTAX),
    hooks=ScopedHandler(
        ResourceKind.HOOK, lambda ctx: _USER_HOOKS if _is_user(ctx) else _PROJECT_HOOKS, _PROJECT_HOOKS
    ),
    instructions=MarkdownInstructions(
        file=_instructions, unsupported_reason="The Devin user rules path is not confirmed"
    ),
    settings=TypedSettings({}),
    write_roots=_write_roots,
    next_steps=lambda ctx: ("Reload Devin Desktop or start a new devin session.",),
    fixtures_version="docs-2026-12",
    verified={
        ResourceKind.MCP: Verification.AGENT,
        ResourceKind.SKILL: Verification.AGENT,
        ResourceKind.INSTRUCTIONS: Verification.AGENT,
    },
)
