from __future__ import annotations

import re
from pathlib import Path

from setmyvibe.contracts import Env, EnvRef, InvalidInputError, JsonValue, McpServer, ResourceKind, ScopeKind, Transport
from setmyvibe.shared.engine.hosts.base import Detect, Host, HostContext, Unsupported, UnsupportedHandler
from setmyvibe.shared.engine.hosts.encoding import reference_map, render_values, string_tuple, timeout_note
from setmyvibe.shared.engine.hosts.handlers.instructions import MarkdownInstructions
from setmyvibe.shared.engine.hosts.handlers.mcp_file import McpInFile
from setmyvibe.shared.engine.hosts.handlers.settings import TypedSettings
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders
from setmyvibe.shared.engine.skill_syntax import SkillFeature, SkillSyntax

# Sources:
# https://kiro.dev/docs/mcp/configuration/
# https://kiro.dev/docs/skills/
# https://kiro.dev/docs/steering/
# https://kiro.dev/docs/hooks/
# https://kiro.dev/docs/permissions/

NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
NAME = "Kiro"

SKILL_SYNTAX = SkillSyntax(
    body_tokens=frozenset({SkillFeature.ARGUMENTS}),
)
_APPROVED_ENV_NOTE = "Kiro expands ${NAME} only for variables listed in its Mcp Approved Env Vars setting"


def root(env: Env) -> Path:
    return env.home / ".kiro"


def _is_user(ctx: HostContext) -> bool:
    return ctx.scope.kind is ScopeKind.USER


def _folder(ctx: HostContext) -> Path:
    return root(ctx.env) if _is_user(ctx) else ctx.project / ".kiro"


def _mcp(ctx: HostContext) -> Path:
    return _folder(ctx) / "settings" / "mcp.json"


def _ref(name: str) -> str:
    return "${" + name + "}"


def encode(server: McpServer, ctx: HostContext) -> tuple[JsonValue, tuple[str, ...]]:
    if server.effective_transport is Transport.SSE:
        raise Unsupported("Kiro has no SSE transport key")
    if server.cwd is not None:
        raise Unsupported("Kiro has no cwd key for MCP servers")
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
    if not server.enabled:
        value["disabled"] = True
    if any(isinstance(v, EnvRef) for v in (*server.env.values(), *server.headers.values())):
        notes = (*notes, _APPROVED_ENV_NOTE)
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
                env=reference_map(raw.get("env"), "${", "}"),
                enabled=enabled,
            )
        if isinstance(raw.get("url"), str):
            return McpServer(
                name=name,
                url=str(raw["url"]),
                headers=reference_map(raw.get("headers"), "${", "}"),
                enabled=enabled,
            )
    except InvalidInputError:
        return None
    return None


def _skills(ctx: HostContext) -> Path:
    return _folder(ctx) / "skills"


def _instructions(ctx: HostContext) -> Path:
    return root(ctx.env) / "steering" / "AGENTS.md" if _is_user(ctx) else ctx.project / "AGENTS.md"


def _write_roots(ctx: HostContext) -> tuple[Path, ...]:
    roots = [root(ctx.env)]
    if not _is_user(ctx):
        roots.append(ctx.project)
    return tuple(roots)


KIRO = Host(
    id="kiro",
    display_name=NAME,
    root=root,
    detect=Detect(executables=("kiro-cli", "kiro"), version_executables=("kiro-cli",)),
    files=lambda ctx: {"mcp": _mcp(ctx)},
    mcp=McpInFile(_mcp, lambda name: ("mcpServers", name), encode, decode, NAME_RE, ("mcpServers",)),
    skills=SkillFolders(_skills, lambda ctx: (_skills(ctx),), syntax=SKILL_SYNTAX),
    hooks=UnsupportedHandler(ResourceKind.HOOK, "Kiro documents no JSON trigger name for most hook events"),
    instructions=MarkdownInstructions(file=_instructions, unsupported_reason="Kiro has no instructions file"),
    settings=TypedSettings({}),
    write_roots=_write_roots,
    next_steps=lambda ctx: ("Restart Kiro. In the Kiro CLI, trust the folder when it asks.",),
    fixtures_version="docs-2026-12",
)
