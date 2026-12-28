from __future__ import annotations

import re
from pathlib import Path

from setmyvibe.contracts import (
    Env,
    EnvRef,
    HookEvent,
    InvalidInputError,
    JsonValue,
    McpServer,
    ResourceKind,
    ScopeKind,
    Transport,
)
from setmyvibe.shared.engine.hosts.base import Detect, Host, HostContext, Unsupported, Verification
from setmyvibe.shared.engine.hosts.encoding import hook_group
from setmyvibe.shared.engine.hosts.handlers.hooks import DeclarativeHooks
from setmyvibe.shared.engine.hosts.handlers.instructions import MarkdownInstructions
from setmyvibe.shared.engine.hosts.handlers.mcp_file import McpInFile
from setmyvibe.shared.engine.hosts.handlers.settings import TypedSettings
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders
from setmyvibe.shared.engine.skill_syntax import SidecarKey, SkillFeature, SkillSyntax, Spelling

# Sources:
# https://learn.chatgpt.com/docs/build-skills

NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
NAME = "Codex"

CODEX_MANUAL_ONLY = Spelling(
    SkillFeature.MANUAL_ONLY, SidecarKey("agents/openai.yaml", ("policy", "allow_implicit_invocation")), False
)
SKILL_SYNTAX = SkillSyntax(
    spellings=(CODEX_MANUAL_ONLY,),
)


def root(env: Env) -> Path:
    return env.path_var("CODEX_HOME") or env.home / ".codex"


def _is_user(ctx: HostContext) -> bool:
    return ctx.scope.kind is ScopeKind.USER


def _config(ctx: HostContext) -> Path:
    return root(ctx.env) / "config.toml" if _is_user(ctx) else ctx.project / ".codex" / "config.toml"


def _hooks_file(ctx: HostContext) -> Path:
    return root(ctx.env) / "hooks.json" if _is_user(ctx) else ctx.project / ".codex" / "hooks.json"


def encode(server: McpServer, ctx: HostContext) -> tuple[JsonValue, tuple[str, ...]]:
    if not server.enabled:
        raise Unsupported("Codex cannot store a disabled server")
    transport = server.effective_transport
    if transport is Transport.SSE:
        raise Unsupported("Codex supports stdio and streamable HTTP only")
    value: dict[str, JsonValue] = {}
    if transport is Transport.STDIO:
        value["command"] = server.command
        if server.args:
            value["args"] = list(server.args)
        literals: dict[str, JsonValue] = {}
        forwarded: list[JsonValue] = []
        for key, item in server.env.items():
            if isinstance(item, EnvRef):
                if item.name != key:
                    raise Unsupported("Codex forwards variables only by their own name (env_vars)")
                forwarded.append(key)
            else:
                literals[key] = item
        if literals:
            value["env"] = literals
        if forwarded:
            value["env_vars"] = forwarded
        if server.cwd is not None:
            value["cwd"] = server.cwd
    else:
        value["url"] = server.url
        plain: dict[str, JsonValue] = {}
        from_env: dict[str, JsonValue] = {}
        for key, item in server.headers.items():
            if isinstance(item, EnvRef):
                from_env[key] = item.name
            else:
                plain[key] = item
        if plain:
            value["http_headers"] = plain
        if from_env:
            value["env_http_headers"] = from_env
    if server.startup_timeout_seconds is not None:
        value["startup_timeout_sec"] = server.startup_timeout_seconds
    return value, ()


def decode(name: str, raw: JsonValue) -> McpServer | None:
    if not isinstance(raw, dict):
        return None
    timeout = raw.get("startup_timeout_sec")
    seconds = timeout if isinstance(timeout, int) and not isinstance(timeout, bool) and timeout > 0 else None
    try:
        if isinstance(raw.get("command"), str):
            env: dict[str, str | EnvRef] = {}
            literals = raw.get("env", {})
            if isinstance(literals, dict):
                env.update({k: str(v) for k, v in literals.items()})
            forwarded = raw.get("env_vars", [])
            if isinstance(forwarded, list):
                env.update({str(k): EnvRef(str(k)) for k in forwarded})
            args = raw.get("args", [])
            cwd = raw.get("cwd")
            return McpServer(
                name=name,
                command=str(raw["command"]),
                args=tuple(str(a) for a in args) if isinstance(args, list) else (),
                cwd=cwd if isinstance(cwd, str) else None,
                env=env,
                startup_timeout_seconds=seconds,
            )
        if isinstance(raw.get("url"), str):
            headers: dict[str, str | EnvRef] = {}
            plain = raw.get("http_headers", {})
            if isinstance(plain, dict):
                headers.update({k: str(v) for k, v in plain.items()})
            from_env = raw.get("env_http_headers", {})
            if isinstance(from_env, dict):
                headers.update({k: EnvRef(str(v)) for k, v in from_env.items()})
            return McpServer(name=name, url=str(raw["url"]), headers=headers, startup_timeout_seconds=seconds)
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


def _skills(ctx: HostContext) -> Path:
    return ctx.env.home / ".agents" / "skills" if _is_user(ctx) else ctx.project / ".agents" / "skills"


def _hook_notes(ctx: HostContext) -> tuple[str, ...]:
    return ("Codex skips a new or changed hook until you trust it in Codex",)


def _next_steps(ctx: HostContext) -> tuple[str, ...]:
    steps = ["Restart Codex."]
    if not _is_user(ctx):
        steps.append("Trust the project in Codex: Codex loads .codex/ files only in trusted projects.")
    return tuple(steps)


def _write_roots(ctx: HostContext) -> tuple[Path, ...]:
    roots = [root(ctx.env)]
    if not _is_user(ctx):
        roots.append(ctx.project)
    return tuple(roots)


CODEX = Host(
    id="codex",
    display_name=NAME,
    root=root,
    root_override="CODEX_HOME",
    detect=Detect(executables=("codex",)),
    files=lambda ctx: {"config": _config(ctx), "hooks": _hooks_file(ctx)},
    mcp=McpInFile(_config, lambda name: ("mcp_servers", name), encode, decode, NAME_RE, ("mcp_servers",)),
    skills=SkillFolders(_skills, lambda ctx: (_skills(ctx),), syntax=SKILL_SYNTAX),
    hooks=DeclarativeHooks(
        file=_hooks_file,
        events=_EVENTS,
        entry=lambda hook, command, ctx: hook_group(hook, command),
        artifact_dir=lambda ctx: root(ctx.env) / "hooks" if _is_user(ctx) else ctx.project / ".codex" / "hooks",
        notes=_hook_notes,
    ),
    instructions=MarkdownInstructions(
        file=lambda ctx: root(ctx.env) / "AGENTS.md" if _is_user(ctx) else ctx.project / "AGENTS.md",
        unsupported_reason="Codex has no instructions file",
    ),
    settings=TypedSettings({}),
    write_roots=_write_roots,
    next_steps=_next_steps,
    fixtures_version="docs-2026-11",
    verified={
        ResourceKind.MCP: Verification.AGENT,
        ResourceKind.HOOK: Verification.AGENT,
        ResourceKind.INSTRUCTIONS: Verification.AGENT,
        ResourceKind.SKILL: Verification.AGENT,
    },
)
