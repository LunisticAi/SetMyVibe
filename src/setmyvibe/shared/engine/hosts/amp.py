from __future__ import annotations

import re
from pathlib import Path

from setmyvibe.contracts import Env, InvalidInputError, JsonValue, McpServer, ResourceKind, ScopeKind, Transport
from setmyvibe.shared.engine.hosts.base import Detect, Host, HostContext, Unsupported, Verification
from setmyvibe.shared.engine.hosts.encoding import reference_map, render_values, string_tuple, timeout_note
from setmyvibe.shared.engine.hosts.handlers.hooks import ArtifactHooks
from setmyvibe.shared.engine.hosts.handlers.instructions import MarkdownInstructions
from setmyvibe.shared.engine.hosts.handlers.mcp_file import McpInFile
from setmyvibe.shared.engine.hosts.handlers.settings import TypedSettings
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders

# Sources:
# https://ampcode.com/docs/customize/mcp
# https://ampcode.com/docs/cli/settings
# https://ampcode.com/docs/customize/skills
# https://ampcode.com/docs/customize/plugins
# https://ampcode.com/docs/customize/agents-md

NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
NAME = "Amp"


def root(env: Env) -> Path:
    return env.home / ".config" / "amp"


def _is_user(ctx: HostContext) -> bool:
    return ctx.scope.kind is ScopeKind.USER


def _folder(ctx: HostContext) -> Path:
    return root(ctx.env) if _is_user(ctx) else ctx.project / ".amp"


def settings_file(ctx: HostContext) -> Path:
    folder = _folder(ctx)
    plain, commented = folder / "settings.json", folder / "settings.jsonc"
    has_plain, has_commented = ctx.probe.exists(plain), ctx.probe.exists(commented)
    if has_plain and has_commented:
        raise Unsupported(f"Both settings.json and settings.jsonc exist in {folder}; keep one")
    return commented if has_commented else plain


def _ref(name: str) -> str:
    return "${" + name + "}"


def encode(server: McpServer, ctx: HostContext) -> tuple[JsonValue, tuple[str, ...]]:
    if server.cwd is not None:
        raise Unsupported("Amp has no cwd key for MCP servers")
    if not server.enabled:
        raise Unsupported("Amp cannot store a disabled server")
    if server.effective_transport is Transport.SSE:
        raise Unsupported("Amp has no SSE transport key")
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
    return value, timeout_note(server, NAME)


def decode(name: str, raw: JsonValue) -> McpServer | None:
    if not isinstance(raw, dict):
        return None
    try:
        if isinstance(raw.get("command"), str):
            return McpServer(
                name=name,
                command=str(raw["command"]),
                args=string_tuple(raw.get("args")),
                env=reference_map(raw.get("env"), "${", "}"),
            )
        if isinstance(raw.get("url"), str):
            return McpServer(name=name, url=str(raw["url"]), headers=reference_map(raw.get("headers"), "${", "}"))
    except InvalidInputError:
        return None
    return None


def _skills(ctx: HostContext) -> Path:
    return ctx.env.home / ".agents" / "skills" if _is_user(ctx) else ctx.project / ".agents" / "skills"


def _instructions(ctx: HostContext) -> Path:
    return root(ctx.env) / "AGENTS.md" if _is_user(ctx) else ctx.project / "AGENTS.md"


def _write_roots(ctx: HostContext) -> tuple[Path, ...]:
    roots = [root(ctx.env), ctx.env.home / ".agents"]
    if not _is_user(ctx):
        roots.append(ctx.project)
    return tuple(roots)


def _next_steps(ctx: HostContext) -> tuple[str, ...]:
    if _is_user(ctx):
        return ("Start a new amp session.",)
    return ("Start a new amp session.", "Run amp mcp approve <name> for each new project MCP server.")


AMP = Host(
    id="amp",
    display_name=NAME,
    root=root,
    detect=Detect(executables=("amp",)),
    files=lambda ctx: {"settings": settings_file(ctx)},
    mcp=McpInFile(settings_file, lambda name: ("amp.mcpServers", name), encode, decode, NAME_RE, ("amp.mcpServers",)),
    skills=SkillFolders(_skills, lambda ctx: (_skills(ctx),)),
    hooks=ArtifactHooks(directory=lambda ctx: _folder(ctx) / "plugins", what="an Amp plugin"),
    instructions=MarkdownInstructions(file=_instructions, unsupported_reason="Amp has no instructions file"),
    settings=TypedSettings({}),
    write_roots=_write_roots,
    next_steps=_next_steps,
    fixtures_version="docs-2026-12",
    verified={
        ResourceKind.MCP: Verification.AGENT,
    },
)
