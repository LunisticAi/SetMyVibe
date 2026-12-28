from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

from setmyvibe.contracts import (
    CliSpec,
    Env,
    EnvRef,
    HookEvent,
    JsonValue,
    McpServer,
    MergeRule,
    ResourceKind,
    ScopeKind,
    Skill,
    Transport,
)
from setmyvibe.shared.engine.hashing import canonical_json
from setmyvibe.shared.engine.hosts import claude, codex
from setmyvibe.shared.engine.hosts.base import CliCommands, Detect, Host, HostContext, Unsupported, UnsupportedHandler
from setmyvibe.shared.engine.hosts.handlers.hooks import ArtifactHooks, DeclarativeHooks
from setmyvibe.shared.engine.hosts.handlers.instructions import MarkdownInstructions
from setmyvibe.shared.engine.hosts.handlers.mcp_cli import McpViaCli
from setmyvibe.shared.engine.hosts.handlers.mcp_file import McpInFile
from setmyvibe.shared.engine.hosts.handlers.settings import TypedSetting, TypedSettings
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders
from setmyvibe.shared.engine.skill_syntax import SkillSyntax

NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _value(v: str | EnvRef) -> str:
    return "${" + v.name + "}" if isinstance(v, EnvRef) else v


def encode(server: McpServer, ctx: HostContext) -> tuple[JsonValue, tuple[str, ...]]:
    if server.effective_transport is Transport.STDIO:
        value: dict[str, JsonValue] = {"command": server.command, "args": list(server.args)}
        if server.env:
            value["env"] = {k: _value(v) for k, v in server.env.items()}
        return value, ()
    http: dict[str, JsonValue] = {"url": server.url}
    if server.headers:
        http["headers"] = {k: _value(v) for k, v in server.headers.items()}
    return http, ()


def decode(name: str, raw: JsonValue) -> McpServer | None:
    if not isinstance(raw, dict) or "command" not in raw:
        return None
    env_raw = raw.get("env", {})
    env: dict[str, str | EnvRef] = {}
    if isinstance(env_raw, dict):
        for k, v in env_raw.items():
            if isinstance(v, str):
                env[k] = EnvRef(v[2:-1]) if v.startswith("${") and v.endswith("}") else v
    args = raw.get("args", [])
    return McpServer(
        name=name,
        command=str(raw["command"]),
        args=tuple(str(a) for a in args) if isinstance(args, list) else (),
        env=env,
    )


def _all_events() -> dict[HookEvent, str]:
    return {event: event.value for event in HookEvent}


def _home(env: Env) -> Path:
    return env.home


def _config(ctx: HostContext) -> Path:
    if ctx.scope.kind is ScopeKind.PROJECT:
        return ctx.project / ".fake" / "config.jsonc"
    return ctx.root / "config.jsonc"


def _rules(ctx: HostContext) -> Path:
    if ctx.scope.kind is ScopeKind.PROJECT:
        return ctx.project / "RULES.md"
    return ctx.root / "RULES.md"


def _write_roots(ctx: HostContext) -> tuple[Path, ...]:
    roots = [ctx.root, ctx.env.home / ".shared-skills"]
    if ctx.scope.kind is ScopeKind.PROJECT:
        roots.append(ctx.project)
    return tuple(roots)


FAKE = Host(
    id="fake",
    display_name="Fake",
    root=lambda env: env.home / ".fake",
    detect=Detect(executables=("fakehost",)),
    files=lambda ctx: {"config": _config(ctx)},
    mcp=McpInFile(_config, lambda name: ("servers", name), encode, decode, NAME_RE, ("servers",)),
    skills=SkillFolders(
        lambda ctx: ctx.env.home / ".shared-skills",
        lambda ctx: (ctx.root / "skills", ctx.env.home / ".shared-skills"),
    ),
    hooks=DeclarativeHooks(
        file=lambda ctx: ctx.root / "hooks.json",
        events=_all_events(),
        entry=lambda hook, command, ctx: {"command": command},
        artifact_dir=lambda ctx: ctx.root / "hooks",
    ),
    instructions=MarkdownInstructions(file=_rules, unsupported_reason="Fake has no rules file"),
    settings=TypedSettings(
        {"fake.tags": TypedSetting(file_alias="config", selector=("tags",), merge=MergeRule.LIST_ADD)}
    ),
    write_roots=_write_roots,
    next_steps=lambda ctx: ("Restart fake.",),
    fixtures_version="1",
)


def _toml_config(ctx: HostContext) -> Path:
    if ctx.scope.kind is ScopeKind.PROJECT:
        return ctx.project / ".faketoml" / "config.toml"
    return ctx.root / "config.toml"


def _toml_rules(ctx: HostContext) -> Path | None:
    return ctx.project / "RULES.md" if ctx.scope.kind is ScopeKind.PROJECT else None


FAKE_TOML = Host(
    id="faketoml",
    display_name="FakeToml",
    root=lambda env: env.home / ".faketoml",
    detect=Detect(executables=("fakehost",)),
    files=lambda ctx: {"config": _toml_config(ctx)},
    mcp=McpInFile(_toml_config, lambda name: ("mcp_servers", name), encode, decode, NAME_RE, ("mcp_servers",)),
    skills=SkillFolders(lambda ctx: ctx.env.home / ".shared-skills", lambda ctx: (ctx.env.home / ".shared-skills",)),
    hooks=ArtifactHooks(directory=lambda ctx: ctx.root / "plugins", what="a plugin"),
    instructions=MarkdownInstructions(file=_toml_rules, unsupported_reason="FakeToml has no user rules file"),
    settings=UnsupportedHandler(ResourceKind.SETTING, "FakeToml has no typed settings"),
    write_roots=_write_roots,
    next_steps=lambda ctx: ("Restart faketoml.",),
    fixtures_version="1",
)


def _claude_json(ctx: HostContext) -> Path:
    return ctx.env.home / ".claude.json"


def _cli_commands(name: str, ctx: HostContext) -> CliCommands:
    def set_argv(value: JsonValue) -> CliSpec:
        return CliSpec(argv=("claude", "mcp", "add-json", "--scope", "user", name, canonical_json(value)))

    def delete_argv() -> CliSpec:
        return CliSpec(argv=("claude", "mcp", "remove", "--scope", "user", name))

    return CliCommands(set_argv=set_argv, delete_argv=delete_argv)


def _cli_encode(server: McpServer, ctx: HostContext) -> tuple[JsonValue, tuple[str, ...]]:
    if server.command is None:
        raise Unsupported("FakeCli supports stdio only")
    return {"type": "stdio", "command": server.command, "args": list(server.args)}, ()


_fallback = McpInFile(_claude_json, lambda name: ("mcpServers", name), _cli_encode, decode, NAME_RE, ("mcpServers",))

FAKE_CLI = Host(
    id="fakecli",
    display_name="FakeCli",
    root=lambda env: env.home / ".fakecli",
    detect=Detect(executables=("claude",)),
    files=lambda ctx: {"claude-json": _claude_json(ctx)},
    mcp=McpViaCli(
        executable="claude",
        observe_file=_claude_json,
        observe_selector=lambda name, ctx: ("mcpServers", name),
        commands=_cli_commands,
        fallback=_fallback,
        encode=_cli_encode,
        decode=decode,
        name_re=NAME_RE,
        listing_selector=("mcpServers",),
    ),
    skills=UnsupportedHandler(ResourceKind.SKILL, "FakeCli has no skills"),
    hooks=UnsupportedHandler(ResourceKind.HOOK, "FakeCli has no hooks"),
    instructions=UnsupportedHandler(ResourceKind.INSTRUCTIONS, "FakeCli has no instructions"),
    settings=UnsupportedHandler(ResourceKind.SETTING, "FakeCli has no typed settings"),
    write_roots=lambda ctx: (ctx.root, ctx.env.home / ".claude.json"),
    next_steps=lambda ctx: ("Restart fakecli.",),
    fixtures_version="1",
)


def with_skill_syntax(host: Host, syntax: SkillSyntax) -> Host:
    assert isinstance(host.skills, SkillFolders)
    return replace(host, skills=SkillFolders(host.skills.write_root, host.skills.read_roots, syntax=syntax))


def converting_hosts() -> tuple[Host, Host]:
    """Two hosts of one skill folder: a Codex-like one and a Claude-like one."""
    return (with_skill_syntax(FAKE, codex.SKILL_SYNTAX), with_skill_syntax(FAKE_TOML, claude.SKILL_SYNTAX))


def manual_only_skill(root: Path) -> Skill:
    folder = root / "skills-src" / "sk"
    folder.mkdir(parents=True, exist_ok=True)
    text = "---\nname: sk\ndescription: Test skill.\ndisable-model-invocation: true\n---\n"
    (folder / "SKILL.md").write_text(text)
    return Skill(id="sk", source=folder)
