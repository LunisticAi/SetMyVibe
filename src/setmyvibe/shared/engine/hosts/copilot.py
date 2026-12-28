from __future__ import annotations

import re
from pathlib import Path

from setmyvibe.contracts import Env, InvalidInputError, JsonValue, McpServer, ResourceKind, ScopeKind, Transport
from setmyvibe.shared.engine.hosts.base import Detect, Host, HostContext, Unsupported, UnsupportedHandler, Verification
from setmyvibe.shared.engine.hosts.encoding import resolve_literal_values, timeout_note
from setmyvibe.shared.engine.hosts.handlers.instructions import MarkdownInstructions
from setmyvibe.shared.engine.hosts.handlers.mcp_file import McpInFile
from setmyvibe.shared.engine.hosts.handlers.settings import TypedSettings
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders
from setmyvibe.shared.engine.skill_syntax import (
    ARGUMENT_HINT,
    CONTEXT_FORK,
    DISABLE_MODEL_INVOCATION,
    USER_INVOCABLE_FALSE,
    SkillSyntax,
)

# Sources:
# https://code.visualstudio.com/docs/agents/reference/agent-skills-reference
# https://code.visualstudio.com/docs/agents/reference/custom-instructions-reference
# https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-custom-instructions

NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
NAME = "GitHub Copilot (VS Code)"

SKILL_SYNTAX = SkillSyntax(
    spellings=(DISABLE_MODEL_INVOCATION, USER_INVOCABLE_FALSE, CONTEXT_FORK, ARGUMENT_HINT),
)


def root(env: Env) -> Path:
    return env.path_var("COPILOT_HOME") or env.home / ".copilot"


def _is_user(ctx: HostContext) -> bool:
    return ctx.scope.kind is ScopeKind.USER


def _mcp(ctx: HostContext) -> Path:
    return root(ctx.env) / "mcp-config.json" if _is_user(ctx) else ctx.project / ".mcp.json"


def encode(server: McpServer, ctx: HostContext) -> tuple[JsonValue, tuple[str, ...]]:
    if not server.enabled:
        raise Unsupported("GitHub Copilot cannot store a disabled server")
    notes = timeout_note(server, NAME)
    transport = server.effective_transport
    value: dict[str, JsonValue]
    if transport is Transport.STDIO:
        value = {"type": "stdio", "command": server.command}
        if server.args:
            value["args"] = list(server.args)
        if server.env:
            value["env"], found = resolve_literal_values(server.env, ctx, NAME)
            notes += found
        if server.cwd is not None:
            if not _is_user(ctx):
                raise Unsupported("The workspace .mcp.json form has no working-directory field")
            value["cwd"] = server.cwd
    else:
        if transport is Transport.SSE and not _is_user(ctx):
            raise Unsupported("The workspace .mcp.json form does not support SSE servers")
        value = {"type": transport.value, "url": server.url}
        if server.headers:
            value["headers"], found = resolve_literal_values(server.headers, ctx, NAME)
            notes += found
    return value, notes


def decode(name: str, raw: JsonValue) -> McpServer | None:
    if not isinstance(raw, dict):
        return None
    try:
        if raw.get("type", "stdio") == "stdio" and isinstance(raw.get("command"), str):
            env = raw.get("env", {})
            args = raw.get("args", [])
            cwd = raw.get("cwd")
            return McpServer(
                name=name,
                command=str(raw["command"]),
                args=tuple(str(a) for a in args) if isinstance(args, list) else (),
                cwd=cwd if isinstance(cwd, str) else None,
                env={k: str(v) for k, v in env.items()} if isinstance(env, dict) else {},
            )
        if raw.get("type") in ("http", "sse") and isinstance(raw.get("url"), str):
            headers = raw.get("headers", {})
            return McpServer(
                name=name,
                url=str(raw["url"]),
                headers={k: str(v) for k, v in headers.items()} if isinstance(headers, dict) else {},
                transport=Transport.SSE if raw.get("type") == "sse" else None,
            )
    except InvalidInputError:
        return None
    return None


def _instructions(ctx: HostContext) -> Path:
    return root(ctx.env) / "copilot-instructions.md" if _is_user(ctx) else ctx.project / "AGENTS.md"


def _skills(ctx: HostContext) -> Path:
    return root(ctx.env) / "skills" if _is_user(ctx) else ctx.project / ".github" / "skills"


def _install_paths(env: Env) -> tuple[Path, ...]:
    if env.os == "windows":
        return (env.local_appdata() / "Programs" / "Microsoft VS Code" / "Code.exe",)
    if env.os == "darwin":
        return (Path("/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code"),)
    return (Path("/usr/share/code/code"), Path("/snap/bin/code"))


def _write_roots(ctx: HostContext) -> tuple[Path, ...]:
    roots = [root(ctx.env)]
    if not _is_user(ctx):
        roots.append(ctx.project)
    return tuple(roots)


COPILOT = Host(
    id="copilot",
    display_name=NAME,
    root=root,
    root_override="COPILOT_HOME",
    detect=Detect(
        executables=("code", "copilot"), install_paths=_install_paths, version_executables=("code", "copilot")
    ),
    files=lambda ctx: {"mcp": _mcp(ctx)},
    mcp=McpInFile(_mcp, lambda name: ("mcpServers", name), encode, decode, NAME_RE, ("mcpServers",)),
    skills=SkillFolders(_skills, lambda ctx: (_skills(ctx),), syntax=SKILL_SYNTAX),
    hooks=UnsupportedHandler(ResourceKind.HOOK, "Copilot hook event names are not confirmed"),
    instructions=MarkdownInstructions(file=_instructions, unsupported_reason="Copilot has no instructions file"),
    settings=TypedSettings({}),
    write_roots=_write_roots,
    next_steps=lambda ctx: ("Reload VS Code.",),
    fixtures_version="docs-2026-11",
    verified={
        ResourceKind.MCP: Verification.AGENT,
        ResourceKind.SKILL: Verification.AGENT,
        ResourceKind.INSTRUCTIONS: Verification.AGENT,
    },
)
