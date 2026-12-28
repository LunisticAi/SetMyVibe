"""Contracts that more than one domain uses: errors, values, scopes, resources, edits, the vibe, the environment snapshot, the service ports, and the vibe request contract."""

from __future__ import annotations

import base64
import hashlib
import re
from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Any, ClassVar, Literal, Protocol, TypeAlias, cast

import platformdirs
from pydantic import BaseModel as PydanticModel
from pydantic import ConfigDict, model_validator

from setmyvibe.shared.engine.hashing import canonical_json, content_hash


class SetmyvibeError(Exception):
    """Base error. code and status are the public contract of the CLI and MCP surfaces."""

    code: ClassVar[str] = "setmyvibe_error"
    status: ClassVar[int] = 422

    @property
    def message(self) -> str:
        return str(self)


class InvalidInputError(SetmyvibeError):
    code = "invalid_input"
    status = 422


class PathEscapeError(InvalidInputError):
    code = "path_escape"
    status = 422


class CodecError(InvalidInputError):
    code = "codec_error"
    status = 422


class ConflictError(SetmyvibeError):
    code = "conflict"
    status = 409


class PlanStaleError(ConflictError):
    code = "stale_plan"
    status = 409


class BlockedError(SetmyvibeError):
    code = "blocked"
    status = 423


class JournalPendingError(BlockedError):
    code = "journal_pending"
    status = 423


class LockTimeoutError(BlockedError):
    code = "lock_timeout"
    status = 423


class ApplyError(SetmyvibeError):
    code = "apply_failed"
    status = 424


class RollbackError(ApplyError):
    code = "rollback_failed"
    status = 424


class HostCommandError(ApplyError):
    code = "host_command_failed"
    status = 424


ERROR_CLASSES: tuple[type[SetmyvibeError], ...] = (
    SetmyvibeError,
    InvalidInputError,
    PathEscapeError,
    CodecError,
    ConflictError,
    PlanStaleError,
    BlockedError,
    JournalPendingError,
    LockTimeoutError,
    ApplyError,
    RollbackError,
    HostCommandError,
)


JsonValue: TypeAlias = "None | bool | int | float | str | list[JsonValue] | dict[str, JsonValue]"
ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


@dataclass(frozen=True, slots=True)
class EnvRef:
    name: str

    def __post_init__(self) -> None:
        if not ENV_NAME_RE.fullmatch(self.name):
            raise InvalidInputError(f"Invalid environment variable name: {self.name!r}")


Value: TypeAlias = "str | EnvRef"


class ScopeKind(StrEnum):
    USER = "user"
    PROJECT = "project"


@dataclass(frozen=True, slots=True, kw_only=True)
class Scope:
    kind: ScopeKind
    project: Path | None = None
    variant: str | None = None

    def __post_init__(self) -> None:
        if self.kind is ScopeKind.USER:
            if self.project is not None or self.variant is not None:
                raise InvalidInputError("The user scope takes no project and no variant")
            return
        if self.project is None or not self.project.is_absolute():
            raise InvalidInputError("A project scope needs an absolute project path")
        if self.variant not in (None, "local"):
            raise InvalidInputError(f"Unknown scope variant: {self.variant!r}")

    def key(self) -> str:
        if self.kind is ScopeKind.USER:
            return "user"
        assert self.project is not None
        suffix = f"#{self.variant}" if self.variant else ""
        return f"project:{self.project.as_posix()}{suffix}"


USER = Scope(kind=ScopeKind.USER)


def scope_from_key(key: str) -> Scope:
    if key == "user":
        return USER
    if key.startswith("project:"):
        text = key[len("project:") :]
        variant: str | None = None
        if text.endswith("#local"):
            text = text[: -len("#local")]
            variant = "local"
        return Scope(kind=ScopeKind.PROJECT, project=Path(text), variant=variant)
    raise InvalidInputError(f"Unknown scope key: {key!r}")


class ResourceKind(StrEnum):
    MCP = "mcp"
    SKILL = "skill"
    HOOK = "hook"
    INSTRUCTIONS = "instructions"
    SETTING = "setting"
    RAW_SETTING = "raw"


class Transport(StrEnum):
    STDIO = "stdio"
    HTTP = "http"
    SSE = "sse"


class HookEvent(StrEnum):
    SESSION_START = "session_start"
    USER_PROMPT_SUBMIT = "user_prompt_submit"
    PRE_TOOL_USE = "pre_tool_use"
    POST_TOOL_USE = "post_tool_use"
    STOP = "stop"
    SESSION_END = "session_end"
    NOTIFICATION = "notification"


class InstallMode(StrEnum):
    SYMLINK = "symlink"
    COPY = "copy"


class InstructionsMode(StrEnum):
    BLOCK = "block"
    FILE = "file"


class Position(StrEnum):
    END = "end"
    START = "start"


class MergeRule(StrEnum):
    SET = "set"
    LIST_ADD = "list-add"
    MAP_SET = "map-set"


NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def _set(obj: object, name: str, value: object) -> None:
    object.__setattr__(obj, name, value)


def _check_hosts(rid: str, hosts: tuple[str, ...] | None) -> None:
    if hosts is not None and len(hosts) == 0:
        raise InvalidInputError(f"{rid}: hosts must not be an empty tuple")


@dataclass(frozen=True, slots=True, kw_only=True)
class Artifact:
    filename: str
    content: bytes

    def __post_init__(self) -> None:
        if not FILENAME_RE.fullmatch(self.filename):
            raise InvalidInputError(f"Invalid artifact filename: {self.filename!r}")


@dataclass(frozen=True, slots=True, kw_only=True)
class McpServer:
    name: str
    command: str | None = None
    args: tuple[str, ...] = ()
    cwd: str | None = None
    env: Mapping[str, Value] = field(default_factory=dict[str, Value])
    url: str | None = None
    headers: Mapping[str, Value] = field(default_factory=dict[str, Value])
    transport: Transport | None = None
    startup_timeout_seconds: int | None = None
    enabled: bool = True
    host_options: Mapping[str, Mapping[str, JsonValue]] = field(default_factory=dict[str, Mapping[str, JsonValue]])
    hosts: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        rid = f"mcp:{self.name}"
        if not NAME_RE.fullmatch(self.name):
            raise InvalidInputError(f"{rid}: invalid name")
        if (self.command is None) == (self.url is None):
            raise InvalidInputError(f"{rid}: set exactly one of command and url")
        if self.transport is Transport.STDIO and self.command is None:
            raise InvalidInputError(f"{rid}: transport stdio needs command")
        if self.transport in (Transport.HTTP, Transport.SSE) and self.url is None:
            raise InvalidInputError(f"{rid}: transport {self.transport} needs url")
        if self.startup_timeout_seconds is not None and self.startup_timeout_seconds <= 0:
            raise InvalidInputError(f"{rid}: startup_timeout_seconds must be positive")
        _check_hosts(rid, self.hosts)
        _set(self, "env", dict(self.env))
        _set(self, "headers", dict(self.headers))
        _set(self, "host_options", {k: dict(v) for k, v in self.host_options.items()})

    @property
    def effective_transport(self) -> Transport:
        if self.transport is not None:
            return self.transport
        return Transport.STDIO if self.command is not None else Transport.HTTP


@dataclass(frozen=True, slots=True, kw_only=True)
class Skill:
    id: str
    source: Path
    install_mode: InstallMode | None = None
    sources: Mapping[str, Path] = field(default_factory=dict[str, Path])
    hosts: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        rid = f"skill:{self.id}"
        if not NAME_RE.fullmatch(self.id):
            raise InvalidInputError(f"{rid}: invalid id")
        if not self.source.is_absolute():
            raise InvalidInputError(f"{rid}: source must be an absolute path")
        for host, path in self.sources.items():
            if not path.is_absolute():
                raise InvalidInputError(f"{rid}: source for {host} must be an absolute path")
        _check_hosts(rid, self.hosts)
        _set(self, "sources", dict(self.sources))


@dataclass(frozen=True, slots=True, kw_only=True)
class Hook:
    id: str
    event: HookEvent
    command: tuple[str, ...] | None = None
    artifacts: Mapping[str, Artifact] = field(default_factory=dict[str, Artifact])
    matcher: str | None = None
    timeout_seconds: int | None = None
    hosts: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        rid = f"hook:{self.id}"
        if not NAME_RE.fullmatch(self.id):
            raise InvalidInputError(f"{rid}: invalid id")
        if not self.command and not self.artifacts:
            raise InvalidInputError(f"{rid}: needs a command or an artifact")
        if self.command and any("{artifact}" in item for item in self.command) and "*" not in self.artifacts:
            raise InvalidInputError(f"{rid}: {{artifact}} needs an artifact under the key '*'")
        if self.timeout_seconds is not None and self.timeout_seconds <= 0:
            raise InvalidInputError(f"{rid}: timeout_seconds must be positive")
        _check_hosts(rid, self.hosts)
        _set(self, "artifacts", dict(self.artifacts))


@dataclass(frozen=True, slots=True, kw_only=True)
class Instructions:
    id: str
    content: str
    mode: InstructionsMode = InstructionsMode.BLOCK
    position: Position = Position.END
    hosts: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        rid = f"instructions:{self.id}"
        if not NAME_RE.fullmatch(self.id):
            raise InvalidInputError(f"{rid}: invalid id")
        _check_hosts(rid, self.hosts)


@dataclass(frozen=True, slots=True, kw_only=True)
class Setting:
    key: str
    value: JsonValue
    hosts: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        if not self.key:
            raise InvalidInputError("setting: key must not be empty")
        _check_hosts(f"setting:{self.key}", self.hosts)


@dataclass(frozen=True, slots=True, kw_only=True)
class RawSetting:
    host: str
    file: str
    selector: tuple[str | int, ...]
    value: JsonValue
    merge: MergeRule = MergeRule.SET
    hosts: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        rid = resource_id(self)
        if not self.selector:
            raise InvalidInputError(f"{rid}: selector must not be empty")
        if self.hosts is not None and self.hosts != (self.host,):
            raise InvalidInputError(f"{rid}: hosts must be None or ({self.host!r},)")


Resource: TypeAlias = McpServer | Skill | Hook | Instructions | Setting | RawSetting


def resource_id(resource: Resource) -> str:
    if isinstance(resource, McpServer):
        return f"mcp:{resource.name}"
    if isinstance(resource, Skill):
        return f"skill:{resource.id}"
    if isinstance(resource, Hook):
        return f"hook:{resource.id}"
    if isinstance(resource, Instructions):
        return f"instructions:{resource.id}"
    if isinstance(resource, Setting):
        return f"setting:{resource.key}"
    return f"raw:{resource.host}:{resource.file}:{'/'.join(str(s) for s in resource.selector)}"


def resource_kind(resource: Resource) -> ResourceKind:
    if isinstance(resource, McpServer):
        return ResourceKind.MCP
    if isinstance(resource, Skill):
        return ResourceKind.SKILL
    if isinstance(resource, Hook):
        return ResourceKind.HOOK
    if isinstance(resource, Instructions):
        return ResourceKind.INSTRUCTIONS
    if isinstance(resource, Setting):
        return ResourceKind.SETTING
    return ResourceKind.RAW_SETTING


def holds_secrets(path: Path) -> bool:
    """True for a config file, which can hold tokens: only the user must read it."""
    return path.suffix in (".json", ".jsonc", ".toml")


class Strategy(StrEnum):
    FILE = "file"
    TREE = "tree"
    CLI = "cli"


class Operation(StrEnum):
    SET = "set"
    SET_DEFAULT = "set-default"
    DELETE = "delete"
    LIST_ADD = "list-add"
    LIST_REMOVE = "list-remove"
    BLOCK_SET = "block-set"
    BLOCK_DELETE = "block-delete"
    WRITE_FILE = "write-file"
    DELETE_FILE = "delete-file"
    PLACE_TREE = "place-tree"
    REMOVE_TREE = "remove-tree"
    CLI_SET = "cli-set"
    CLI_DELETE = "cli-delete"


Selector: TypeAlias = tuple[str | int, ...]
# Relative POSIX path and its new bytes in a placed skill folder; None deletes the file.
Overrides: TypeAlias = tuple[tuple[str, bytes | None], ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class Location:
    strategy: Strategy
    path: Path
    selector: Selector = ()

    def key(self) -> str:
        return f"{self.strategy.value}:{self.path.as_posix()}:{canonical_json(list(self.selector))}"


@dataclass(frozen=True, slots=True, kw_only=True)
class TreeSpec:
    source: Path
    mode: InstallMode
    store: Path | None = None
    overrides: Overrides = ()

    def __post_init__(self) -> None:
        if (self.mode is InstallMode.SYMLINK) != (self.store is not None):
            raise InvalidInputError("a symlink skill needs a store entry; a copy skill has none")
        paths = [rel for rel, _ in self.overrides]
        if paths != sorted(set(paths)):
            raise InvalidInputError("skill overrides must be sorted and unique")
        for rel, data in self.overrides:
            pure = PurePosixPath(rel)
            if not rel or pure.is_absolute() or ".." in pure.parts or pure.as_posix() != rel:
                raise InvalidInputError(f"invalid skill override path: {rel!r}")
            if rel == "SKILL.md" and data is None:
                raise InvalidInputError("a skill override cannot delete SKILL.md")


def tree_spec_to_json(spec: TreeSpec) -> dict[str, JsonValue]:
    return {
        "source": spec.source.as_posix(),
        "mode": spec.mode.value,
        "store": spec.store.as_posix() if spec.store else None,
        "overrides": {
            rel: None if data is None else base64.b64encode(data).decode("ascii") for rel, data in spec.overrides
        },
    }


def tree_spec_from_json(raw: Mapping[str, JsonValue]) -> TreeSpec:
    store = raw.get("store")
    encoded = cast(dict[str, str | None], raw.get("overrides") or {})
    return TreeSpec(
        source=Path(str(raw["source"])),
        mode=InstallMode(str(raw["mode"])),
        store=Path(str(store)) if store else None,
        overrides=tuple(
            (rel, None if text is None else base64.b64decode(text)) for rel, text in sorted(encoded.items())
        ),
    )


def record_store(hints: Mapping[str, JsonValue]) -> Path | None:
    """The store entry that the hints of a placed skill folder name, if any."""
    raw = hints.get("store")
    return Path(raw) if isinstance(raw, str) and raw else None


@dataclass(frozen=True, slots=True, kw_only=True)
class CliSpec:
    argv: tuple[str, ...]
    cwd: Path | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class Edit:
    location: Location
    operation: Operation
    value: JsonValue | bytes | TreeSpec | CliSpec = None
    hints: Mapping[str, JsonValue] = field(default_factory=dict[str, JsonValue])


OWNER_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")


@dataclass(frozen=True, slots=True, kw_only=True)
class LegacyEntry:
    host: str
    file: str
    selector: tuple[str | int, ...]
    match: Mapping[str, JsonValue]
    scope: ScopeKind = ScopeKind.USER

    def matches(self, value: JsonValue) -> bool:
        """True when the value is a mapping that holds every key of match with an equal value."""
        return isinstance(value, dict) and all(key in value and value[key] == want for key, want in self.match.items())


@dataclass(frozen=True, slots=True, kw_only=True)
class Vibe:
    owner: str
    resources: tuple[Resource, ...]
    legacy: tuple[LegacyEntry, ...] = ()

    def __post_init__(self) -> None:
        if not OWNER_RE.fullmatch(self.owner):
            raise InvalidInputError(f"Invalid owner: {self.owner!r}")
        seen: set[str] = set()
        for resource in self.resources:
            rid = resource_id(resource)
            if rid in seen:
                raise InvalidInputError(f"Duplicate resource id in vibe {self.owner}: {rid}")
            seen.add(rid)

    def digest(self) -> str:
        return content_hash(self.to_json())

    def to_json(self) -> JsonValue:
        return {"owner": self.owner, "resources": [_resource_to_json(r) for r in self.resources]}

    @classmethod
    def from_json(cls, data: JsonValue) -> Vibe:
        if not isinstance(data, dict) or not isinstance(data.get("owner"), str):
            raise InvalidInputError("Vibe JSON needs an owner")
        raw_resources = data.get("resources", [])
        if not isinstance(raw_resources, list):
            raise InvalidInputError("Vibe JSON resources must be a list")
        return cls(
            owner=cast(str, data["owner"]),
            resources=tuple(_resource_from_json(item) for item in raw_resources),
        )


def _value_to_json(value: Value) -> JsonValue:
    return {"env": value.name} if isinstance(value, EnvRef) else value


def _value_from_json(raw: JsonValue) -> Value:
    if isinstance(raw, str):
        return raw
    if isinstance(raw, dict) and set(raw) == {"env"} and isinstance(raw["env"], str):
        return EnvRef(raw["env"])
    raise InvalidInputError(f"Invalid value: {raw!r}")


def _hosts(hosts: tuple[str, ...] | None) -> JsonValue:
    return None if hosts is None else list(hosts)


def _resource_to_json(resource: Resource) -> JsonValue:
    kind = resource_kind(resource).value
    if isinstance(resource, McpServer):
        return {
            "kind": kind,
            "name": resource.name,
            "command": resource.command,
            "args": list(resource.args),
            "cwd": resource.cwd,
            "env": {k: _value_to_json(v) for k, v in resource.env.items()},
            "url": resource.url,
            "headers": {k: _value_to_json(v) for k, v in resource.headers.items()},
            "transport": resource.transport.value if resource.transport else None,
            "startup_timeout_seconds": resource.startup_timeout_seconds,
            "enabled": resource.enabled,
            "host_options": {k: dict(v) for k, v in resource.host_options.items()},
            "hosts": _hosts(resource.hosts),
        }
    if isinstance(resource, Skill):
        return {
            "kind": kind,
            "id": resource.id,
            "source": resource.source.as_posix(),
            "install_mode": resource.install_mode.value if resource.install_mode is not None else None,
            "sources": {k: v.as_posix() for k, v in resource.sources.items()},
            "hosts": _hosts(resource.hosts),
        }
    if isinstance(resource, Hook):
        return {
            "kind": kind,
            "id": resource.id,
            "event": resource.event.value,
            "command": None if resource.command is None else list(resource.command),
            "artifacts": {
                k: {"filename": a.filename, "content": {"base64": base64.b64encode(a.content).decode("ascii")}}
                for k, a in resource.artifacts.items()
            },
            "matcher": resource.matcher,
            "timeout_seconds": resource.timeout_seconds,
            "hosts": _hosts(resource.hosts),
        }
    if isinstance(resource, Instructions):
        return {
            "kind": kind,
            "id": resource.id,
            "content": resource.content,
            "mode": resource.mode.value,
            "position": resource.position.value,
            "hosts": _hosts(resource.hosts),
        }
    if isinstance(resource, Setting):
        return {"kind": kind, "key": resource.key, "value": resource.value, "hosts": _hosts(resource.hosts)}
    return {
        "kind": kind,
        "host": resource.host,
        "file": resource.file,
        "selector": list(resource.selector),
        "value": resource.value,
        "merge": resource.merge.value,
        "hosts": _hosts(resource.hosts),
    }


def _opt_hosts(raw: JsonValue) -> tuple[str, ...] | None:
    if raw is None:
        return None
    if isinstance(raw, list) and all(isinstance(x, str) for x in raw):
        return tuple(cast(list[str], raw))
    raise InvalidInputError(f"Invalid hosts: {raw!r}")


def _opt_install_mode(raw: Mapping[str, JsonValue]) -> InstallMode | None:
    mode = _opt_str(raw, "install_mode")
    return InstallMode(mode) if mode is not None else None


def _str(raw: Mapping[str, JsonValue], key: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str):
        raise InvalidInputError(f"Vibe JSON: {key} must be a string")
    return value


def _opt_str(raw: Mapping[str, JsonValue], key: str) -> str | None:
    value = raw.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise InvalidInputError(f"Vibe JSON: {key} must be a string")
    return value


def _opt_int(raw: Mapping[str, JsonValue], key: str) -> int | None:
    value = raw.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvalidInputError(f"Vibe JSON: {key} must be an integer")
    return value


def _mapping(raw: Mapping[str, JsonValue], key: str) -> dict[str, JsonValue]:
    value = raw.get(key, {})
    if not isinstance(value, dict):
        raise InvalidInputError(f"Vibe JSON: {key} must be a mapping")
    return value


def _resource_from_json(raw: JsonValue) -> Resource:
    if not isinstance(raw, dict):
        raise InvalidInputError("Vibe JSON: a resource must be a mapping")
    kind = raw.get("kind")
    if kind == "mcp":
        args = raw.get("args", [])
        if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
            raise InvalidInputError("Vibe JSON: args must be a list of strings")
        transport = _opt_str(raw, "transport")
        return McpServer(
            name=_str(raw, "name"),
            command=_opt_str(raw, "command"),
            args=tuple(cast(list[str], args)),
            cwd=_opt_str(raw, "cwd"),
            env={k: _value_from_json(v) for k, v in _mapping(raw, "env").items()},
            url=_opt_str(raw, "url"),
            headers={k: _value_from_json(v) for k, v in _mapping(raw, "headers").items()},
            transport=Transport(transport) if transport else None,
            startup_timeout_seconds=_opt_int(raw, "startup_timeout_seconds"),
            enabled=raw.get("enabled", True) is not False,
            host_options={k: cast(dict[str, JsonValue], v) for k, v in _mapping(raw, "host_options").items()},
            hosts=_opt_hosts(raw.get("hosts")),
        )
    if kind == "skill":
        return Skill(
            id=_str(raw, "id"),
            source=Path(_str(raw, "source")),
            install_mode=_opt_install_mode(raw),
            sources={k: Path(cast(str, v)) for k, v in _mapping(raw, "sources").items()},
            hosts=_opt_hosts(raw.get("hosts")),
        )
    if kind == "hook":
        command = raw.get("command")
        artifacts: dict[str, Artifact] = {}
        for key, item in _mapping(raw, "artifacts").items():
            if not isinstance(item, dict):
                raise InvalidInputError("Vibe JSON: invalid artifact")
            content = item.get("content")
            if not isinstance(content, dict) or not isinstance(content.get("base64"), str):
                raise InvalidInputError("Vibe JSON: invalid artifact content")
            artifacts[key] = Artifact(
                filename=_str(item, "filename"), content=base64.b64decode(cast(str, content["base64"]))
            )
        return Hook(
            id=_str(raw, "id"),
            event=HookEvent(_str(raw, "event")),
            command=None if command is None else tuple(cast(list[str], command)),
            artifacts=artifacts,
            matcher=_opt_str(raw, "matcher"),
            timeout_seconds=_opt_int(raw, "timeout_seconds"),
            hosts=_opt_hosts(raw.get("hosts")),
        )
    if kind == "instructions":
        return Instructions(
            id=_str(raw, "id"),
            content=_str(raw, "content"),
            mode=InstructionsMode(_str(raw, "mode")),
            position=Position(_str(raw, "position")),
            hosts=_opt_hosts(raw.get("hosts")),
        )
    if kind == "setting":
        return Setting(key=_str(raw, "key"), value=raw.get("value"), hosts=_opt_hosts(raw.get("hosts")))
    if kind == "raw":
        selector = raw.get("selector")
        if not isinstance(selector, list):
            raise InvalidInputError("Vibe JSON: selector must be a list")
        return RawSetting(
            host=_str(raw, "host"),
            file=_str(raw, "file"),
            selector=tuple(cast(list[str | int], selector)),
            value=raw.get("value"),
            merge=MergeRule(_str(raw, "merge")),
            hosts=_opt_hosts(raw.get("hosts")),
        )
    raise InvalidInputError(f"Vibe JSON: unknown resource kind {kind!r}")


@dataclass(frozen=True, slots=True, kw_only=True)
class Env:
    """A snapshot of the process environment. Only the runtime reads the real environment."""

    os: Literal["linux", "darwin", "windows"]
    home: Path
    vars: Mapping[str, str]
    cwd: Path

    @classmethod
    def from_mapping(cls, variables: Mapping[str, str], *, platform: str, home: Path, cwd: Path) -> Env:
        name: Literal["linux", "darwin", "windows"]
        if platform == "win32":
            name = "windows"
        elif platform == "darwin":
            name = "darwin"
        else:
            name = "linux"
        return cls(os=name, home=home, vars=dict(variables), cwd=cwd)

    def var(self, name: str) -> str | None:
        value = self.vars.get(name)
        return value if value else None

    def path_var(self, name: str) -> Path | None:
        value = self.var(name)
        if value is None:
            return None
        if value == "~" or value.startswith(("~/", "~\\")):
            return self.home / value[2:]
        path = Path(value)
        return path if path.is_absolute() else self.cwd / path

    def state_dir(self) -> Path:
        override = self.path_var("SETMYVIBE_STATE_DIR")
        if override is not None:
            return override
        return Path(platformdirs.user_state_dir("setmyvibe", appauthor=False))

    def config_dir(self) -> Path:
        override = self.path_var("SETMYVIBE_CONFIG_DIR")
        if override is not None:
            return override
        return Path(platformdirs.user_config_dir("setmyvibe", appauthor=False))

    def data_dir(self) -> Path:
        override = self.path_var("SETMYVIBE_DATA_DIR")
        if override is not None:
            return override
        return Path(platformdirs.user_data_dir("setmyvibe", appauthor=False))

    def skill_store_dir(self) -> Path:
        return self.data_dir() / "skills"

    def skill_store_entry(self, owner: str, skill_id: str, dest: Path) -> Path:
        key = hashlib.sha256(dest.as_posix().encode("utf-8")).hexdigest()[:16]
        return self.skill_store_dir() / owner / skill_id / key

    def local_appdata(self) -> Path:
        return self.path_var("LOCALAPPDATA") or self.home / "AppData" / "Local"

    def roaming_appdata(self) -> Path:
        return self.path_var("APPDATA") or self.home / "AppData" / "Roaming"


# --- service ports: every side effect of the domain goes through one of these ---


@dataclass(frozen=True, slots=True)
class Completed:
    returncode: int
    stdout: str
    stderr: str


@dataclass(frozen=True, slots=True)
class TreeState:
    kind: Literal["absent", "link", "dir", "other"]
    target: Path | None
    hash: str | None


class ToolProbe(Protocol):
    def which(self, name: str) -> Path | None: ...
    def running(self, name: str) -> bool: ...
    def exists(self, path: Path) -> bool: ...
    def version(self, executable: Path, args: tuple[str, ...]) -> str | None: ...


class FilesystemPort(Protocol):
    def read_bytes(self, path: Path) -> bytes | None: ...
    def atomic_write(self, path: Path, data: bytes, *, secret: bool) -> None: ...
    def delete_file(self, path: Path) -> None: ...
    def file_mode(self, path: Path) -> int | None: ...
    def make_private_dirs(self, folder: Path) -> None: ...
    def make_private_file(self, path: Path) -> None: ...
    def link_target(self, path: Path) -> Path | None: ...
    def write_destination(self, path: Path) -> Path: ...
    def tree_files(
        self, folder: Path, overrides: Sequence[tuple[str, bytes | None]] = (), *, links: bool = False
    ) -> dict[str, str]: ...
    def tree_hash(
        self, folder: Path, overrides: Sequence[tuple[str, bytes | None]] = (), *, links: bool = False
    ) -> str: ...
    def copy_tree(self, src: Path, dst: Path) -> None: ...
    def can_symlink(self, folder: Path) -> bool: ...
    def lock(self, path: Path, *, timeout: float) -> AbstractContextManager[object]: ...


class ProcessPort(ToolProbe, Protocol):
    def run(self, argv: Sequence[str], *, timeout: float = 30, cwd: Path | None = None) -> Completed: ...
    def run_cli(self, spec: CliSpec, *, timeout: float = 30) -> None: ...


class SkillFolderPort(Protocol):
    def observe(self, dest: Path, store: Path | None = None) -> TreeState: ...
    def place(self, dest: Path, spec: TreeSpec) -> dict[str, JsonValue]: ...
    def remove(self, dest: Path, hints: dict[str, JsonValue]) -> None: ...
    def restore(self, dest: Path, backup: Path | None, hints: dict[str, JsonValue]) -> None: ...
    def remove_store(self, store: Path) -> None: ...


@dataclass(frozen=True, slots=True)
class Services:
    """The side effects of one request. The runtime builds it; operations receive it as a parameter."""

    files: FilesystemPort
    processes: ProcessPort
    skills: SkillFolderPort


# --- results of the operations ---


@dataclass(frozen=True, slots=True, kw_only=True)
class Detection:
    host_id: str
    display_name: str
    installed: bool
    configurable: bool
    version: str | None
    executable: Path | None
    config_root: Path
    reasons: tuple[str, ...]


# --- the request contract: a vibe as one JSON value ---


class _Document(PydanticModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class EnvReferenceDocument(_Document):
    """A value that the agent reads from its environment: { "env": "NAME" }."""

    env: str


class McpDocument(_Document):
    name: str
    command: str | None = None
    args: list[str] = []
    cwd: str | None = None
    env: dict[str, str | EnvReferenceDocument] = {}
    url: str | None = None
    headers: dict[str, str | EnvReferenceDocument] = {}
    transport: str | None = None
    startup_timeout_seconds: int | None = None
    enabled: bool = True
    host_options: dict[str, dict[str, Any]] = {}
    hosts: list[str] | None = None


class SkillDocument(_Document):
    id: str
    source: str
    install_mode: str | None = None
    sources: dict[str, str] = {}
    hosts: list[str] | None = None


class ArtifactDocument(_Document):
    """A hook script: its file name, and either a path to read or the content itself."""

    filename: str
    path: str | None = None
    content: str | None = None

    @model_validator(mode="after")
    def _one_source(self) -> ArtifactDocument:
        if (self.path is None) == (self.content is None):
            raise ValueError("an artifact needs exactly one of path and content")
        return self


class HookDocument(_Document):
    id: str
    event: str
    command: list[str] | None = None
    matcher: str | None = None
    timeout_seconds: int | None = None
    hosts: list[str] | None = None
    artifact: ArtifactDocument | None = None
    artifacts: dict[str, ArtifactDocument] = {}


class InstructionsDocument(_Document):
    id: str
    content: str | None = None
    content_file: str | None = None
    mode: str = "block"
    position: str = "end"
    hosts: list[str] | None = None


class SettingDocument(_Document):
    key: str
    value: Any
    hosts: list[str] | None = None


class RawSettingDocument(_Document):
    host: str
    file: str
    selector: list[str | int] = []
    value: Any
    merge: str = "set"
    hosts: list[str] | None = None


class LegacyDocument(_Document):
    """An entry that an older tool wrote: remove it when the item at the selector holds every key of match."""

    host: str
    file: str
    selector: list[str | int]
    match: dict[str, Any]
    scope: Literal["user", "project"] = "user"


class VibeDocument(_Document):
    """The request contract of a vibe. It mirrors the tables of the vibe file."""

    owner: str = "user"
    mcp: list[McpDocument] = []
    skill: list[SkillDocument] = []
    hook: list[HookDocument] = []
    instructions: list[InstructionsDocument] = []
    setting: list[SettingDocument] = []
    raw_setting: list[RawSettingDocument] = []
    legacy: list[LegacyDocument] = []
