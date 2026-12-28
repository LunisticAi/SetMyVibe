from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from setmyvibe.contracts import (
    CliSpec,
    Env,
    HookEvent,
    InvalidInputError,
    JsonValue,
    McpServer,
    MergeRule,
    Resource,
    ResourceKind,
    ScopeKind,
    Transport,
    Value,
)
from setmyvibe.shared.engine.hashing import canonical_json
from setmyvibe.shared.engine.hosts.base import (
    CliCommands,
    Detect,
    Host,
    HostContext,
    ResourceHandler,
    Target,
    Unsupported,
    Verification,
)
from setmyvibe.shared.engine.hosts.encoding import env_name_if_reference, hook_group, render_values, timeout_note
from setmyvibe.shared.engine.hosts.handlers.hooks import DeclarativeHooks
from setmyvibe.shared.engine.hosts.handlers.instructions import MarkdownInstructions
from setmyvibe.shared.engine.hosts.handlers.mcp_cli import McpViaCli
from setmyvibe.shared.engine.hosts.handlers.mcp_file import McpInFile
from setmyvibe.shared.engine.hosts.handlers.scoped import ScopedHandler
from setmyvibe.shared.engine.hosts.handlers.settings import TypedSetting, TypedSettings
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders
from setmyvibe.shared.engine.skill_syntax import (
    ALLOWED_TOOLS,
    ARGUMENT_HINT,
    CONTEXT_FORK,
    DISABLE_MODEL_INVOCATION,
    PATHS,
    USER_INVOCABLE_FALSE,
    SkillFeature,
    SkillSyntax,
)

# Sources:
# https://code.claude.com/docs/en/skills

NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
NAME = "Claude Code"

SKILL_SYNTAX = SkillSyntax(
    spellings=(DISABLE_MODEL_INVOCATION, USER_INVOCABLE_FALSE, CONTEXT_FORK, ARGUMENT_HINT, ALLOWED_TOOLS, PATHS),
    body_tokens=frozenset({SkillFeature.ARGUMENTS, SkillFeature.SHELL_COMMANDS, SkillFeature.SKILL_DIR}),
    name_pattern=None,
    requires_description=False,
    description_max=1536,
)


def root(env: Env) -> Path:
    return env.path_var("CLAUDE_CONFIG_DIR") or env.home / ".claude"


def claude_json(env: Env) -> Path:
    if env.path_var("CLAUDE_CONFIG_DIR") is not None:
        return root(env) / ".claude.json"
    return env.home / ".claude.json"


def _is_user(ctx: HostContext) -> bool:
    return ctx.scope.kind is ScopeKind.USER


def _is_local(ctx: HostContext) -> bool:
    return ctx.scope.variant == "local"


def _settings_file(ctx: HostContext) -> Path:
    if _is_user(ctx):
        return root(ctx.env) / "settings.json"
    folder = ctx.project / ".claude"
    return folder / ("settings.local.json" if _is_local(ctx) else "settings.json")


def _mcp_json(ctx: HostContext) -> Path:
    return ctx.project / ".mcp.json"


def _ref(name: str) -> str:
    return "${" + name + "}"


def _encode(server: McpServer, ctx: HostContext, *, empty_args: bool) -> tuple[JsonValue, tuple[str, ...]]:
    if server.cwd is not None:
        raise Unsupported("Claude Code has no cwd key for MCP servers")
    if not server.enabled:
        raise Unsupported("Claude Code cannot store a disabled server")
    notes = timeout_note(server, NAME, "it uses MCP_TIMEOUT")
    transport = server.effective_transport
    value: dict[str, JsonValue]
    if transport is Transport.STDIO:
        value = {"type": "stdio", "command": server.command}
        if server.args or empty_args:
            value["args"] = list(server.args)
        if server.env:
            value["env"] = render_values(server.env, _ref)
    else:
        value = {"type": transport.value, "url": server.url}
        if server.headers:
            value["headers"] = render_values(server.headers, _ref)
    return value, notes


def encode(server: McpServer, ctx: HostContext) -> tuple[JsonValue, tuple[str, ...]]:
    """The entry in `.mcp.json`, a file that other agents share."""
    return _encode(server, ctx, empty_args=False)


def encode_stored(server: McpServer, ctx: HostContext) -> tuple[JsonValue, tuple[str, ...]]:
    """The entry as `claude mcp add-json` stores it in `.claude.json`: a stdio server always has `args`."""
    return _encode(server, ctx, empty_args=True)


def _value(raw: JsonValue) -> Value:
    return env_name_if_reference(raw, "${", "}") if isinstance(raw, str) else str(raw)


def decode(name: str, raw: JsonValue) -> McpServer | None:
    if not isinstance(raw, dict):
        return None
    kind = raw.get("type", "stdio" if "command" in raw else "http")
    env = raw.get("env", {})
    headers = raw.get("headers", {})
    env_map = {k: _value(v) for k, v in env.items()} if isinstance(env, dict) else {}
    header_map = {k: _value(v) for k, v in headers.items()} if isinstance(headers, dict) else {}
    try:
        if kind == "stdio" and isinstance(raw.get("command"), str):
            args = raw.get("args", [])
            return McpServer(
                name=name,
                command=str(raw["command"]),
                args=tuple(str(a) for a in args) if isinstance(args, list) else (),
                env=env_map,
            )
        if kind in ("http", "sse") and isinstance(raw.get("url"), str):
            return McpServer(
                name=name,
                url=str(raw["url"]),
                headers=header_map,
                transport=Transport(str(kind)) if kind == "sse" else None,
            )
    except InvalidInputError:
        return None
    return None


def _commands(scope: str, cwd: Callable[[HostContext], Path | None]) -> Callable[[str, HostContext], CliCommands]:
    def build(name: str, ctx: HostContext) -> CliCommands:
        place = cwd(ctx)

        def set_argv(value: JsonValue) -> CliSpec:
            return CliSpec(argv=("claude", "mcp", "add-json", "--scope", scope, name, canonical_json(value)), cwd=place)

        def delete_argv() -> CliSpec:
            return CliSpec(argv=("claude", "mcp", "remove", "--scope", scope, name), cwd=place)

        return CliCommands(set_argv=set_argv, delete_argv=delete_argv)

    return build


_user_fallback = McpInFile(
    lambda ctx: claude_json(ctx.env), lambda name: ("mcpServers", name), encode_stored, decode, NAME_RE, ("mcpServers",)
)
_user_cli = McpViaCli(
    executable="claude",
    observe_file=lambda ctx: claude_json(ctx.env),
    observe_selector=lambda name, ctx: ("mcpServers", name),
    commands=_commands("user", lambda ctx: None),
    fallback=_user_fallback,
    encode=encode_stored,
    decode=decode,
    name_re=NAME_RE,
    listing_selector=("mcpServers",),
)


def _local_selector(name: str, ctx: HostContext) -> tuple[str | int, ...]:
    return ("projects", ctx.project.as_posix(), "mcpServers", name)


class _LocalEntry(McpInFile):
    """The local scope keeps each entry under its project in `.claude.json`, so the selector needs the context."""

    def targets(self, resource: Resource, ctx: HostContext) -> tuple[Target, ...]:
        assert isinstance(resource, McpServer)
        selector = _local_selector(resource.name, ctx)
        return tuple(
            replace(target, location=replace(target.location, selector=selector))
            for target in super().targets(resource, ctx)
        )


_local_cli = McpViaCli(
    executable="claude",
    observe_file=lambda ctx: claude_json(ctx.env),
    observe_selector=_local_selector,
    commands=_commands("local", lambda ctx: ctx.project),
    fallback=_LocalEntry(
        lambda ctx: claude_json(ctx.env),
        lambda name: ("mcpServers", name),
        encode_stored,
        decode,
        NAME_RE,
        ("mcpServers",),
    ),
    encode=encode_stored,
    decode=decode,
    name_re=NAME_RE,
    listing_selector=("mcpServers",),
)
_project_file = McpInFile(_mcp_json, lambda name: ("mcpServers", name), encode, decode, NAME_RE, ("mcpServers",))


def _select_mcp(ctx: HostContext) -> ResourceHandler:
    if _is_user(ctx):
        return _user_cli
    return _local_cli if _is_local(ctx) else _project_file


_EVENTS = {
    HookEvent.SESSION_START: "SessionStart",
    HookEvent.USER_PROMPT_SUBMIT: "UserPromptSubmit",
    HookEvent.PRE_TOOL_USE: "PreToolUse",
    HookEvent.POST_TOOL_USE: "PostToolUse",
    HookEvent.STOP: "Stop",
    HookEvent.SESSION_END: "SessionEnd",
    HookEvent.NOTIFICATION: "Notification",
}


def _skills_root(ctx: HostContext) -> Path:
    return root(ctx.env) / "skills" if _is_user(ctx) else ctx.project / ".claude" / "skills"


def _instructions(ctx: HostContext) -> Path | None:
    if _is_user(ctx):
        return root(ctx.env) / "CLAUDE.md"
    return ctx.project / ("CLAUDE.local.md" if _is_local(ctx) else "CLAUDE.md")


def _strings(value: JsonValue) -> None:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise InvalidInputError("This setting must be a list of strings")


def _string_map(value: JsonValue) -> None:
    if not isinstance(value, dict) or not all(isinstance(v, str) for v in value.values()):
        raise InvalidInputError("claude.env must be a mapping of strings")


def _files(ctx: HostContext) -> dict[str, Path]:
    files = {"settings": _settings_file(ctx)}
    if _is_user(ctx):
        files["claude-json"] = claude_json(ctx.env)
    else:
        files["mcp"] = _mcp_json(ctx)
    return files


def _write_roots(ctx: HostContext) -> tuple[Path, ...]:
    roots = [root(ctx.env), claude_json(ctx.env)]
    if not _is_user(ctx):
        roots.append(ctx.project)
    return tuple(roots)


def _executables(env: Env) -> tuple[Path, ...]:
    if env.os == "windows":
        return (env.home / ".local" / "bin" / "claude.exe",)
    return (env.home / ".local" / "bin" / "claude", env.home / ".claude" / "local" / "claude")


CLAUDE = Host(
    id="claude",
    display_name=NAME,
    variants=("local",),
    root_override="CLAUDE_CONFIG_DIR",
    root=root,
    detect=Detect(executables=("claude",), install_paths=_executables),
    files=_files,
    mcp=ScopedHandler(ResourceKind.MCP, _select_mcp, _user_fallback),
    skills=SkillFolders(_skills_root, lambda ctx: (_skills_root(ctx),), syntax=SKILL_SYNTAX),
    hooks=DeclarativeHooks(
        file=_settings_file,
        events=_EVENTS,
        entry=lambda hook, command, ctx: hook_group(hook, command),
        artifact_dir=lambda ctx: root(ctx.env) / "hooks" if _is_user(ctx) else ctx.project / ".claude" / "hooks",
    ),
    instructions=MarkdownInstructions(file=_instructions, unsupported_reason="Claude Code has no instructions file"),
    settings=TypedSettings(
        {
            "claude.permissions.allow": TypedSetting(
                file_alias="settings", selector=("permissions", "allow"), merge=MergeRule.LIST_ADD, validate=_strings
            ),
            "claude.permissions.deny": TypedSetting(
                file_alias="settings", selector=("permissions", "deny"), merge=MergeRule.LIST_ADD, validate=_strings
            ),
            "claude.env": TypedSetting(
                file_alias="settings", selector=("env",), merge=MergeRule.MAP_SET, validate=_string_map
            ),
        }
    ),
    write_roots=_write_roots,
    next_steps=lambda ctx: ("Restart Claude Code to load the new configuration.",),
    fixtures_version="2.1.346",
    verified={
        ResourceKind.MCP: Verification.AGENT,
        ResourceKind.HOOK: Verification.AGENT,
        ResourceKind.SETTING: Verification.SCHEMA,
    },
)
