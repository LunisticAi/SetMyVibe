from __future__ import annotations

import re
from pathlib import Path

from setmyvibe.contracts import (
    Edit,
    Env,
    Hook,
    HookEvent,
    InvalidInputError,
    JsonValue,
    Location,
    McpServer,
    Operation,
    ResourceKind,
    ScopeKind,
    Strategy,
    Transport,
)
from setmyvibe.shared.engine.hosts.base import Detect, Host, HostContext, Unsupported, Verification
from setmyvibe.shared.engine.hosts.encoding import env_name_if_reference, render_values, timeout_note
from setmyvibe.shared.engine.hosts.handlers.hooks import DeclarativeHooks
from setmyvibe.shared.engine.hosts.handlers.instructions import MarkdownInstructions
from setmyvibe.shared.engine.hosts.handlers.mcp_file import McpInFile
from setmyvibe.shared.engine.hosts.handlers.settings import TypedSettings
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders
from setmyvibe.shared.engine.skill_syntax import DISABLE_MODEL_INVOCATION, PATHS, SkillSyntax

# Sources:
# https://cursor.com/docs/skills

NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
NAME = "Cursor"

SKILL_SYNTAX = SkillSyntax(
    spellings=(DISABLE_MODEL_INVOCATION, PATHS),
)


def root(env: Env) -> Path:
    return env.home / ".cursor"


def _is_user(ctx: HostContext) -> bool:
    return ctx.scope.kind is ScopeKind.USER


def _mcp(ctx: HostContext) -> Path:
    return root(ctx.env) / "mcp.json" if _is_user(ctx) else ctx.project / ".cursor" / "mcp.json"


def _hooks_file(ctx: HostContext) -> Path:
    return root(ctx.env) / "hooks.json" if _is_user(ctx) else ctx.project / ".cursor" / "hooks.json"


def _ref(name: str) -> str:
    return "${env:" + name + "}"


def encode(server: McpServer, ctx: HostContext) -> tuple[JsonValue, tuple[str, ...]]:
    if server.cwd is not None:
        raise Unsupported("Cursor has no cwd key for MCP servers")
    if not server.enabled:
        raise Unsupported("Cursor cannot store a disabled server")
    notes = timeout_note(server, NAME)
    value: dict[str, JsonValue]
    if server.effective_transport is Transport.STDIO:
        value = {"command": server.command}
        if server.args:
            value["args"] = list(server.args)
        if server.env:
            value["env"] = render_values(server.env, _ref)
    else:
        value = {"url": server.url}
        if server.headers:
            value["headers"] = render_values(server.headers, _ref)
    return value, notes


def decode(name: str, raw: JsonValue) -> McpServer | None:
    if not isinstance(raw, dict):
        return None
    try:
        if isinstance(raw.get("command"), str):
            env = raw.get("env", {})
            args = raw.get("args", [])
            return McpServer(
                name=name,
                command=str(raw["command"]),
                args=tuple(str(a) for a in args) if isinstance(args, list) else (),
                env={k: env_name_if_reference(str(v), "${env:", "}") for k, v in env.items()}
                if isinstance(env, dict)
                else {},
            )
        if isinstance(raw.get("url"), str):
            headers = raw.get("headers", {})
            return McpServer(
                name=name,
                url=str(raw["url"]),
                headers={k: env_name_if_reference(str(v), "${env:", "}") for k, v in headers.items()}
                if isinstance(headers, dict)
                else {},
            )
    except InvalidInputError:
        return None
    return None


_EVENTS = {
    HookEvent.SESSION_START: "sessionStart",
    HookEvent.USER_PROMPT_SUBMIT: "beforeSubmitPrompt",
    HookEvent.PRE_TOOL_USE: "preToolUse",
    HookEvent.POST_TOOL_USE: "postToolUse",
    HookEvent.STOP: "stop",
    HookEvent.SESSION_END: "sessionEnd",
}


def _entry(hook: Hook, command: str, ctx: HostContext) -> JsonValue:
    value: dict[str, JsonValue] = {"type": "command", "command": command}
    if hook.timeout_seconds is not None:
        value["timeout"] = hook.timeout_seconds
    if hook.matcher is not None:
        value["matcher"] = hook.matcher
    return value


def _pre_edits(ctx: HostContext) -> tuple[Edit, ...]:
    location = Location(strategy=Strategy.FILE, path=_hooks_file(ctx), selector=("version",))
    return (Edit(location=location, operation=Operation.SET_DEFAULT, value=1),)


def _skills_write(ctx: HostContext) -> Path:
    return ctx.env.home / ".agents" / "skills" if _is_user(ctx) else ctx.project / ".agents" / "skills"


def _skills_reads(ctx: HostContext) -> tuple[Path, ...]:
    if _is_user(ctx):
        home = ctx.env.home
        return (
            root(ctx.env) / "skills",
            home / ".agents" / "skills",
            home / ".claude" / "skills",
            home / ".codex" / "skills",
        )
    project = ctx.project
    return (
        project / ".agents" / "skills",
        project / ".cursor" / "skills",
        project / ".claude" / "skills",
        project / ".codex" / "skills",
    )


def _instructions(ctx: HostContext) -> Path | None:
    return None if _is_user(ctx) else ctx.project / "AGENTS.md"


def _install_paths(env: Env) -> tuple[Path, ...]:
    if env.os == "darwin":
        return (Path("/Applications/Cursor.app/Contents/MacOS/Cursor"),)
    if env.os == "windows":
        return (env.local_appdata() / "Programs" / "cursor" / "Cursor.exe",)
    return (Path("/usr/share/cursor/cursor"), Path("/opt/Cursor/cursor"))


def _write_roots(ctx: HostContext) -> tuple[Path, ...]:
    roots = [root(ctx.env), ctx.env.home / ".agents"]
    if not _is_user(ctx):
        roots.append(ctx.project)
    return tuple(roots)


CURSOR = Host(
    id="cursor",
    display_name=NAME,
    root=root,
    detect=Detect(
        executables=("cursor-agent", "cursor"), install_paths=_install_paths, version_executables=("cursor-agent",)
    ),
    files=lambda ctx: {"mcp": _mcp(ctx), "hooks": _hooks_file(ctx)},
    mcp=McpInFile(_mcp, lambda name: ("mcpServers", name), encode, decode, NAME_RE, ("mcpServers",)),
    skills=SkillFolders(_skills_write, _skills_reads, syntax=SKILL_SYNTAX),
    hooks=DeclarativeHooks(
        file=_hooks_file,
        events=_EVENTS,
        entry=_entry,
        artifact_dir=lambda ctx: root(ctx.env) / "hooks" if _is_user(ctx) else ctx.project / ".cursor" / "hooks",
        pre_edits=_pre_edits,
    ),
    instructions=MarkdownInstructions(
        file=_instructions, unsupported_reason="Cursor user rules live in the Cursor settings, not in a file"
    ),
    settings=TypedSettings({}),
    write_roots=_write_roots,
    next_steps=lambda ctx: ("Reload the Cursor window.",),
    fixtures_version="docs-2026-11",
    verified={
        ResourceKind.MCP: Verification.AGENT,
    },
)
