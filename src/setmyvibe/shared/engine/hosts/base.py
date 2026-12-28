from __future__ import annotations

import re
import shlex
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from setmyvibe.contracts import (
    CliSpec,
    Detection,
    Edit,
    Env,
    HostCommandError,
    InvalidInputError,
    JsonValue,
    Location,
    Operation,
    Position,
    Resource,
    ResourceKind,
    Scope,
    ScopeKind,
    ToolProbe,
    TreeSpec,
)

_HOST_ID_RE = re.compile(r"^[a-z][a-z0-9-]{0,31}$")


def _no_paths(env: Env) -> tuple[Path, ...]:
    return ()


@dataclass(frozen=True, slots=True, kw_only=True)
class Detect:
    executables: tuple[str, ...]
    install_paths: Callable[[Env], tuple[Path, ...]] = _no_paths
    version_args: tuple[str, ...] = ("--version",)
    version_executables: tuple[str, ...] | None = None


@dataclass(frozen=True, slots=True)
class Support:
    ok: bool
    reason: str | None = None


class Unsupported(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True, kw_only=True)
class HostContext:
    host: Host
    env: Env
    scope: Scope
    owner: str
    root: Path
    probe: ToolProbe

    @property
    def project(self) -> Path:
        if self.scope.kind is ScopeKind.USER or self.scope.project is None:
            raise InvalidInputError(f"{self.host.display_name}: this setting needs a project scope")
        return self.scope.project


@dataclass(frozen=True, slots=True, kw_only=True)
class CliCommands:
    set_argv: Callable[[JsonValue], CliSpec]
    delete_argv: Callable[[], CliSpec]


@dataclass(frozen=True, slots=True, kw_only=True)
class Target:
    location: Location
    operation: Operation
    value: JsonValue | bytes | TreeSpec
    cli: CliCommands | None = None
    reads: tuple[Path, ...] = ()
    pre_edits: tuple[Edit, ...] = ()
    notes: tuple[str, ...] = ()
    shell_command: str | None = None
    position: Position = Position.END


class ResourceHandler(Protocol):
    kind: ResourceKind

    def supports(self, resource: Resource, ctx: HostContext) -> Support: ...
    def targets(self, resource: Resource, ctx: HostContext) -> tuple[Target, ...]: ...
    def decode(self, name: str, raw: JsonValue) -> Resource | None: ...


class UnsupportedHandler:
    def __init__(self, kind: ResourceKind, reason: str) -> None:
        self.kind = kind
        self._reason = reason

    def supports(self, resource: Resource, ctx: HostContext) -> Support:
        return Support(False, self._reason)

    def targets(self, resource: Resource, ctx: HostContext) -> tuple[Target, ...]:
        raise Unsupported(self._reason)

    def decode(self, name: str, raw: JsonValue) -> Resource | None:
        return None


class Verification(StrEnum):
    """How a test proves that a host accepts a kind of resource."""

    AGENT = "agent"  # the real agent loads the resource
    SCHEMA = "schema"  # the written file passes the official schema of the agent
    DOCS = "docs"  # the format comes from the agent documentation


@dataclass(frozen=True, slots=True, kw_only=True)
class Host:
    id: str
    display_name: str
    root: Callable[[Env], Path]
    detect: Detect
    files: Callable[[HostContext], Mapping[str, Path]]
    mcp: ResourceHandler
    skills: ResourceHandler
    hooks: ResourceHandler
    instructions: ResourceHandler
    settings: ResourceHandler
    write_roots: Callable[[HostContext], tuple[Path, ...]]
    next_steps: Callable[[HostContext], tuple[str, ...]]
    fixtures_version: str
    variants: tuple[str, ...] = field(default=())
    root_override: str | None = None
    verified: Mapping[ResourceKind, Verification] = field(default_factory=dict[ResourceKind, Verification])

    def __post_init__(self) -> None:
        if not _HOST_ID_RE.fullmatch(self.id):
            raise InvalidInputError(f"Invalid host id: {self.id!r}")

    def handler(self, kind: ResourceKind) -> ResourceHandler:
        if kind is ResourceKind.MCP:
            return self.mcp
        if kind is ResourceKind.SKILL:
            return self.skills
        if kind is ResourceKind.HOOK:
            return self.hooks
        if kind is ResourceKind.INSTRUCTIONS:
            return self.instructions
        if kind is ResourceKind.SETTING:
            return self.settings
        from setmyvibe.shared.engine.hosts.handlers.settings import RAW_SETTINGS

        return RAW_SETTINGS


def _windows_quote(arg: str) -> str:
    """One argument in the quoting rules of the Windows C runtime."""
    quote = " " in arg or "\t" in arg or not arg
    out: list[str] = ['"'] if quote else []
    backslashes = 0
    for char in arg:
        if char == "\\":
            backslashes += 1
        elif char == '"':
            out.append("\\" * (backslashes * 2) + '\\"')
            backslashes = 0
        else:
            out.append("\\" * backslashes + char)
            backslashes = 0
    out.append("\\" * backslashes)
    if quote:
        out.append("\\" * backslashes + '"')
    return "".join(out)


def shell_command(argv: tuple[str, ...] | list[str], os_name: str) -> str:
    if os_name == "windows":
        return " ".join(_windows_quote(arg) for arg in argv)
    return shlex.join(argv)


def detect_host(host: Host, env: Env, probe: ToolProbe, *, versions: bool) -> Detection:
    reasons: list[str] = []
    executable: Path | None = None
    for name in host.detect.executables:
        found = probe.which(name)
        if found is not None:
            executable = found
            reasons.append(f"{name} found on PATH at {found}")
            break
    if executable is None:
        for candidate in host.detect.install_paths(env):
            if probe.exists(candidate):
                executable = candidate
                reasons.append(f"{candidate.name} found at {candidate}")
                break
    if executable is None:
        reasons.append(f"No {' or '.join(host.detect.executables)} executable found")
    root = host.root(env)
    root_exists = probe.exists(root)
    if root_exists:
        reasons.append(f"Config folder {root} exists")
    version: str | None = None
    allowed = host.detect.version_executables
    if versions and executable is not None and (allowed is None or executable.stem in allowed):
        try:
            version = probe.version(executable, host.detect.version_args)
            if version is None:
                reasons.append(f"{executable.name} did not report a version")
        except HostCommandError as exc:
            reasons.append(f"Version check failed: {exc}")
    return Detection(
        host_id=host.id,
        display_name=host.display_name,
        installed=executable is not None,
        configurable=executable is not None or root_exists,
        version=version,
        executable=executable,
        config_root=root,
        reasons=tuple(reasons),
    )
