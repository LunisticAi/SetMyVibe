from __future__ import annotations

import re
from pathlib import Path

from setmyvibe.contracts import (
    Env,
    InvalidInputError,
    JsonValue,
    McpServer,
    MergeRule,
    ResourceKind,
    ScopeKind,
    Transport,
)
from setmyvibe.shared.engine.hosts.base import Detect, Host, HostContext, Unsupported, Verification
from setmyvibe.shared.engine.hosts.encoding import env_name_if_reference, render_values
from setmyvibe.shared.engine.hosts.handlers.hooks import ArtifactHooks
from setmyvibe.shared.engine.hosts.handlers.instructions import MarkdownInstructions
from setmyvibe.shared.engine.hosts.handlers.mcp_file import McpInFile
from setmyvibe.shared.engine.hosts.handlers.settings import TypedSetting, TypedSettings
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders
from setmyvibe.shared.engine.skill_syntax import DISABLE_MODEL_INVOCATION, SkillSyntax

# Sources:
# https://opencode.ai/docs/skills

NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
NAME = "OpenCode"

SKILL_SYNTAX = SkillSyntax(
    spellings=(DISABLE_MODEL_INVOCATION,),
    name_pattern=None,
    description_max=None,
)


def root(env: Env) -> Path:
    return (env.path_var("XDG_CONFIG_HOME") or env.home / ".config") / "opencode"


def _is_user(ctx: HostContext) -> bool:
    return ctx.scope.kind is ScopeKind.USER


def _folder(ctx: HostContext) -> Path:
    return root(ctx.env) if _is_user(ctx) else ctx.project


def config_file(ctx: HostContext) -> Path:
    folder = _folder(ctx)
    plain, commented = folder / "opencode.json", folder / "opencode.jsonc"
    has_plain, has_commented = ctx.probe.exists(plain), ctx.probe.exists(commented)
    if has_plain and has_commented:
        raise Unsupported(f"Both opencode.json and opencode.jsonc exist in {folder}; keep one")
    return commented if has_commented else plain


def _ref(name: str) -> str:
    return "{env:" + name + "}"


def encode(server: McpServer, ctx: HostContext) -> tuple[JsonValue, tuple[str, ...]]:
    transport = server.effective_transport
    value: dict[str, JsonValue]
    if transport is Transport.STDIO:
        assert server.command is not None
        value = {"type": "local", "command": [server.command, *server.args]}
        if server.env:
            value["environment"] = render_values(server.env, _ref)
        if server.cwd is not None:
            value["cwd"] = server.cwd
        if not server.enabled:
            value["disabled"] = True
        if server.startup_timeout_seconds is not None:
            value["timeout"] = {"startup": server.startup_timeout_seconds * 1000}
    else:
        value = {"type": "remote", "url": server.url}
        if server.headers:
            value["headers"] = render_values(server.headers, _ref)
        if not server.enabled:
            value["disabled"] = True
    return value, ()


def decode(name: str, raw: JsonValue) -> McpServer | None:
    if not isinstance(raw, dict):
        return None
    try:
        if raw.get("type") == "local" and isinstance(raw.get("command"), list) and raw["command"]:
            command = [str(c) for c in raw["command"]]  # type: ignore[union-attr]
            env_raw = raw.get("environment", {})
            env = (
                {k: env_name_if_reference(str(v), "{env:", "}") for k, v in env_raw.items()}
                if isinstance(env_raw, dict)
                else {}
            )
            cwd = raw.get("cwd")
            return McpServer(
                name=name,
                command=command[0],
                args=tuple(command[1:]),
                cwd=cwd if isinstance(cwd, str) else None,
                env=env,
                enabled=raw.get("disabled") is not True,
            )
        if raw.get("type") == "remote" and isinstance(raw.get("url"), str):
            headers = raw.get("headers", {})
            return McpServer(
                name=name,
                url=str(raw["url"]),
                headers=(
                    {k: env_name_if_reference(str(v), "{env:", "}") for k, v in headers.items()}
                    if isinstance(headers, dict)
                    else {}
                ),
                enabled=raw.get("disabled") is not True,
            )
    except InvalidInputError:
        return None
    return None


def _skills_write(ctx: HostContext) -> Path:
    return ctx.env.home / ".agents" / "skills" if _is_user(ctx) else ctx.project / ".agents" / "skills"


def _skills_reads(ctx: HostContext) -> tuple[Path, ...]:
    if _is_user(ctx):
        return (root(ctx.env) / "skills", ctx.env.home / ".claude" / "skills", ctx.env.home / ".agents" / "skills")
    return (
        ctx.project / ".opencode" / "skills",
        ctx.project / ".claude" / "skills",
        ctx.project / ".agents" / "skills",
    )


def _strings(value: JsonValue) -> None:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise InvalidInputError("opencode.instructions must be a list of strings")


def _files(ctx: HostContext) -> dict[str, Path]:
    return {"config": config_file(ctx)}


def _write_roots(ctx: HostContext) -> tuple[Path, ...]:
    roots = [root(ctx.env), ctx.env.home / ".agents"]
    if not _is_user(ctx):
        roots.append(ctx.project)
    return tuple(roots)


OPENCODE = Host(
    id="opencode",
    display_name=NAME,
    root=root,
    root_override="XDG_CONFIG_HOME",
    detect=Detect(executables=("opencode",)),
    files=_files,
    mcp=McpInFile(config_file, lambda name: ("mcp", "servers", name), encode, decode, NAME_RE, ("mcp", "servers")),
    skills=SkillFolders(_skills_write, _skills_reads, syntax=SKILL_SYNTAX),
    hooks=ArtifactHooks(
        directory=lambda ctx: root(ctx.env) / "plugins" if _is_user(ctx) else ctx.project / ".opencode" / "plugins",
        what="an OpenCode plugin",
    ),
    instructions=MarkdownInstructions(
        file=lambda ctx: root(ctx.env) / "AGENTS.md" if _is_user(ctx) else ctx.project / "AGENTS.md",
        unsupported_reason="OpenCode has no instructions file",
    ),
    settings=TypedSettings(
        {
            "opencode.instructions": TypedSetting(
                file_alias="config", selector=("instructions",), merge=MergeRule.LIST_ADD, validate=_strings
            )
        }
    ),
    write_roots=_write_roots,
    next_steps=lambda ctx: ("Restart OpenCode.",),
    fixtures_version="docs-2026-11",
    verified={
        ResourceKind.MCP: Verification.AGENT,
        ResourceKind.SKILL: Verification.AGENT,
        ResourceKind.HOOK: Verification.AGENT,
        ResourceKind.SETTING: Verification.SCHEMA,
    },
)
