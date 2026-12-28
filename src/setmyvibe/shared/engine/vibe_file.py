"""The vibe file and the vibe document: parse, build, and edit. Pure; reads go through the read function given."""

from __future__ import annotations

import re
import tomllib
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, cast

import tomlkit
from pydantic import BaseModel as PydanticModel
from pydantic import ValidationError
from tomlkit.items import Table as TomlTable

from setmyvibe.contracts import (
    Artifact,
    Env,
    EnvRef,
    FilesystemPort,
    Hook,
    HookDocument,
    HookEvent,
    InstallMode,
    Instructions,
    InstructionsDocument,
    InstructionsMode,
    InvalidInputError,
    LegacyEntry,
    McpDocument,
    McpServer,
    MergeRule,
    Position,
    RawSetting,
    RawSettingDocument,
    Resource,
    ScopeKind,
    Setting,
    SettingDocument,
    Skill,
    SkillDocument,
    Transport,
    Value,
    Vibe,
    VibeDocument,
    resource_id,
    resource_kind,
)

_TOP = {"owner", "mcp", "skill", "hook", "instructions", "setting", "raw_setting"}
_MCP = {
    "name", "command", "args", "cwd", "env", "url", "headers", "transport",
    "startup_timeout_seconds", "enabled", "host_options", "hosts",
}  # fmt: skip
_SKILL = {"id", "source", "install_mode", "sources", "hosts"}
_HOOK = {"id", "event", "command", "matcher", "timeout_seconds", "hosts", "artifact", "artifacts"}
_HOST_KEY_RE = re.compile(r"^[a-z][a-z0-9-]*$")
_INSTRUCTIONS = {"id", "content", "content_file", "mode", "position", "hosts"}
_SETTING = {"key", "value", "hosts"}
_RAW = {"host", "file", "selector", "value", "merge", "hosts"}


def _check_keys(table: str, data: Mapping[str, Any], allowed: set[str]) -> None:
    for key in data:
        if key not in allowed:
            raise InvalidInputError(f"Unknown key '{key}' in [{table}]")


def _tables(data: Mapping[str, Any], name: str) -> list[dict[str, Any]]:
    raw = data.get(name, [])
    if not isinstance(raw, list) or not all(isinstance(x, dict) for x in cast(list[Any], raw)):
        raise InvalidInputError(f"[[{name}]] must be an array of tables")
    return cast(list[dict[str, Any]], raw)


def _check_types(model: type[PydanticModel], table: str, data: Mapping[str, Any]) -> None:
    """Check the types that the request contract declares, without conversion: a string is not a list of strings."""
    # env and headers, hosts and the artifacts have checks of their own, with messages that say what to write.
    typed = {k: v for k, v in data.items() if k not in ("env", "headers", "hosts", "artifact", "artifacts")}
    try:
        model.model_validate(typed, strict=True)
    except ValidationError as exc:
        # A missing key is reported when the resource is built.
        for error in exc.errors():
            if error["type"] != "missing":
                key = ".".join(str(part) for part in error["loc"])
                raise InvalidInputError(f"[{table}] {key}: {error['msg']}") from exc


def _artifact(where: str, spec: object, *, base: Path, home: Path, read: Callable[[Path], bytes]) -> Artifact:
    if not isinstance(spec, dict) or set(cast(dict[str, Any], spec)) not in (
        {"filename", "path"},
        {"filename", "content"},
    ):
        raise InvalidInputError(f"[hook] {where} needs filename and path")
    data = cast(dict[str, Any], spec)
    if not all(isinstance(v, str) for v in data.values()):
        source = "content" if "content" in data else "path"
        raise InvalidInputError(f"[hook] {where} filename and {source} must be strings")
    if "content" in data:
        return Artifact(filename=data["filename"], content=data["content"].encode("utf-8"))
    return Artifact(filename=data["filename"], content=read(resolve_path(data["path"], base=base, home=home)))


def _hosts(table: str, data: Mapping[str, Any]) -> tuple[str, ...] | None:
    raw = data.get("hosts")
    if raw is None:
        return None
    if not isinstance(raw, list) or not all(isinstance(x, str) for x in cast(list[Any], raw)):
        raise InvalidInputError(f"[{table}] hosts must be a list of strings")
    return tuple(cast(list[str], raw))


def _value(table: str, raw: Any) -> Value:
    if isinstance(raw, str):
        return raw
    if isinstance(raw, dict) and set(cast(dict[str, Any], raw)) == {"env"} and isinstance(raw["env"], str):
        return EnvRef(raw["env"])
    raise InvalidInputError(f'[{table}] a value must be a string or {{ env = "NAME" }}')


def _values(table: str, data: Mapping[str, Any], key: str) -> dict[str, Value]:
    raw = data.get(key, {})
    if not isinstance(raw, dict):
        raise InvalidInputError(f"[{table}] {key} must be a table")
    return {k: _value(table, v) for k, v in cast(dict[str, Any], raw).items()}


def resolve_path(text: str, *, base: Path, home: Path) -> Path:
    """A path as a user writes it: ~ is the home folder, and a relative path starts at base."""
    if text == "~" or text.startswith(("~/", "~\\")):
        return home / text[2:]
    path = Path(text)
    return path if path.is_absolute() else base / path


def _decode(data: bytes, path: Path) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise InvalidInputError(f"{path} is not UTF-8 text: {exc.reason} at byte {exc.start}") from exc


def parse_vibe_file(text: str, *, base: Path, home: Path, read: Callable[[Path], bytes]) -> Vibe:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise InvalidInputError(f"The vibe file is not valid TOML: {exc}") from exc
    return vibe_from_data(data, base=base, home=home, read=read)


def vibe_from_document(document: VibeDocument, *, base: Path, home: Path, read: Callable[[Path], bytes]) -> Vibe:
    """Build the vibe of a request contract. It runs the checks of the vibe file, then adds the legacy entries."""
    data = document.model_dump(mode="json", exclude_none=True, exclude={"legacy"})
    vibe = vibe_from_data(data, base=base, home=home, read=read)
    legacy = tuple(
        LegacyEntry(
            host=item.host,
            file=item.file,
            selector=tuple(item.selector),
            match=item.match,
            scope=ScopeKind(item.scope),
        )
        for item in document.legacy
    )
    return Vibe(owner=vibe.owner, resources=vibe.resources, legacy=legacy)


def vibe_from_data(data: Mapping[str, Any], *, base: Path, home: Path, read: Callable[[Path], bytes]) -> Vibe:
    _check_keys("top level", data, _TOP)
    owner = data.get("owner", "user")
    if not isinstance(owner, str):
        raise InvalidInputError("owner must be a string")
    resources: list[Resource] = []
    try:
        for t in _tables(data, "mcp"):
            _check_keys("mcp", t, _MCP)
            _check_types(McpDocument, "mcp", t)
            transport = t.get("transport")
            resources.append(
                McpServer(
                    name=t.get("name", ""),
                    command=t.get("command"),
                    args=tuple(t.get("args", ())),
                    cwd=t.get("cwd"),
                    env=_values("mcp", t, "env"),
                    url=t.get("url"),
                    headers=_values("mcp", t, "headers"),
                    transport=Transport(transport) if transport else None,
                    startup_timeout_seconds=t.get("startup_timeout_seconds"),
                    enabled=t.get("enabled", True),
                    host_options=t.get("host_options", {}),
                    hosts=_hosts("mcp", t),
                )
            )
        for t in _tables(data, "skill"):
            _check_keys("skill", t, _SKILL)
            _check_types(SkillDocument, "skill", t)
            if "source" not in t:
                raise InvalidInputError("[skill] needs a source")
            resources.append(
                Skill(
                    id=t.get("id", ""),
                    source=resolve_path(t["source"], base=base, home=home),
                    install_mode=InstallMode(t["install_mode"]) if "install_mode" in t else None,
                    sources={k: resolve_path(v, base=base, home=home) for k, v in t.get("sources", {}).items()},
                    hosts=_hosts("skill", t),
                )
            )
        for t in _tables(data, "hook"):
            _check_keys("hook", t, _HOOK)
            _check_types(HookDocument, "hook", t)
            artifacts: dict[str, Artifact] = {}
            if "artifact" in t:
                artifacts["*"] = _artifact("artifact", t["artifact"], base=base, home=home, read=read)
            host_artifacts: object = t.get("artifacts", {})
            if not isinstance(host_artifacts, dict):
                raise InvalidInputError("[hook] artifacts must be a table of host ids")
            for host_id, spec in cast(dict[str, Any], host_artifacts).items():
                if host_id == "*":
                    raise InvalidInputError("[hook] artifacts keys are host ids; use artifact for the command artifact")
                if not _HOST_KEY_RE.fullmatch(host_id):
                    raise InvalidInputError(f"[hook] artifacts key {host_id!r} is not a host id")
                artifacts[host_id] = _artifact(f"artifacts.{host_id}", spec, base=base, home=home, read=read)
            command = t.get("command")
            resources.append(
                Hook(
                    id=t.get("id", ""),
                    event=HookEvent(t.get("event", "")),
                    command=None if command is None else tuple(command),
                    artifacts=artifacts,
                    matcher=t.get("matcher"),
                    timeout_seconds=t.get("timeout_seconds"),
                    hosts=_hosts("hook", t),
                )
            )
        for t in _tables(data, "instructions"):
            _check_keys("instructions", t, _INSTRUCTIONS)
            _check_types(InstructionsDocument, "instructions", t)
            if ("content" in t) == ("content_file" in t):
                raise InvalidInputError("[instructions] needs exactly one of content and content_file")
            if "content" in t:
                content_text = t["content"]
            else:
                content_path = resolve_path(t["content_file"], base=base, home=home)
                content_text = _decode(read(content_path), content_path)
            resources.append(
                Instructions(
                    id=t.get("id", ""),
                    content=content_text,
                    mode=InstructionsMode(t.get("mode", "block")),
                    position=Position(t.get("position", "end")),
                    hosts=_hosts("instructions", t),
                )
            )
        for t in _tables(data, "setting"):
            _check_keys("setting", t, _SETTING)
            _check_types(SettingDocument, "setting", t)
            resources.append(Setting(key=t.get("key", ""), value=t.get("value"), hosts=_hosts("setting", t)))
        for t in _tables(data, "raw_setting"):
            _check_keys("raw_setting", t, _RAW)
            _check_types(RawSettingDocument, "raw_setting", t)
            resources.append(
                RawSetting(
                    host=t.get("host", ""),
                    file=t.get("file", ""),
                    selector=tuple(t.get("selector", ())),
                    value=t.get("value"),
                    merge=MergeRule(t.get("merge", "set")),
                    hosts=_hosts("raw_setting", t),
                )
            )
    except ValueError as exc:
        raise InvalidInputError(f"Invalid vibe file: {exc}") from exc
    return Vibe(owner=owner, resources=tuple(resources))


Mirrored = McpServer | Skill | Instructions
_TRIVIA_RE = re.compile(r"[ \t]*(#.*)?\r?\n?")


def _plain_values(values: Mapping[str, Value]) -> dict[str, Any]:
    return {k: {"env": v.name} if isinstance(v, EnvRef) else v for k, v in values.items()}


def _fields(resource: Mirrored) -> dict[str, Any]:
    """The keys of the table of a resource, without the keys that hold their default."""
    if isinstance(resource, McpServer):
        kind_fields: dict[str, Any] = {
            "name": resource.name,
            "command": resource.command,
            "args": list(resource.args) or None,
            "cwd": resource.cwd,
            "env": _plain_values(resource.env) or None,
            "url": resource.url,
            "headers": _plain_values(resource.headers) or None,
            "transport": None if resource.transport is None else resource.transport.value,
            "startup_timeout_seconds": resource.startup_timeout_seconds,
            "enabled": None if resource.enabled else False,
            "host_options": {k: dict(v) for k, v in resource.host_options.items()} or None,
        }
    elif isinstance(resource, Skill):
        kind_fields = {
            "id": resource.id,
            "source": resource.source.as_posix(),
            "install_mode": None if resource.install_mode is None else resource.install_mode.value,
            "sources": {k: v.as_posix() for k, v in resource.sources.items()} or None,
        }
    else:
        kind_fields = {
            "id": resource.id,
            "content": resource.content,
            "mode": None if resource.mode is InstructionsMode.BLOCK else resource.mode.value,
            "position": None if resource.position is Position.END else resource.position.value,
        }
    kind_fields["hosts"] = None if resource.hosts is None else list(resource.hosts)
    return {k: v for k, v in kind_fields.items() if v is not None}


def _item(value: Any) -> Any:
    if not isinstance(value, dict):
        return value
    inline = tomlkit.inline_table()
    for key, item in cast(dict[str, Any], value).items():
        inline[key] = _item(item)
    return inline


def _sync(table: Any, before: Mapping[str, Any], after: Mapping[str, Any]) -> None:
    """Write the keys that differ; a key with the same value keeps its text."""
    for key in [*before, *(k for k in after if k not in before)]:
        old, new = before.get(key), after.get(key)
        if old == new:
            continue
        if key == "content":
            table.pop("content_file", None)
        if new is None:
            table.pop(key, None)
        elif isinstance(table.get(key), TomlTable) and isinstance(new, dict):
            _sync(table[key], cast(dict[str, Any], old or {}), cast(dict[str, Any], new))
        else:
            table[key] = _item(new)


def _kind(resource: Resource) -> str:
    return "mcp" if isinstance(resource, McpServer) else resource_kind(resource).value


def _header_path(line: str) -> tuple[list[str], bool] | None:
    """The keys of a table header line, and whether it opens an element of an array of tables."""
    if not line.lstrip().startswith("["):
        return None
    try:
        node: Any = tomllib.loads(line)
    except tomllib.TOMLDecodeError:
        return None
    keys: list[str] = []
    while isinstance(node, dict) and node:
        key, node = next(iter(cast(dict[str, Any], node).items()))
        keys.append(key)
        if isinstance(node, list) and node:
            node = cast(list[Any], node)[0]
    return keys, line.lstrip().startswith("[[")


def _is_toml(text: str) -> bool:
    try:
        tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return False
    return True


def _lines(text: str) -> list[str]:
    """The lines of TOML text with their ends. Only LF ends a line: a comment can hold a Unicode line separator."""
    return re.findall(r"[^\n]*\n|[^\n]+", text)


def _line_ends(produced: str, like: str) -> str:
    """The produced text with Windows line ends, when most lines of like have them."""
    if like.count("\r\n") * 2 <= like.count("\n"):
        return produced
    return re.sub(r"(?<!\r)\n", "\r\n", produced)


def _segments(text: str) -> tuple[list[str], dict[tuple[str, int], list[int]]]:
    """Cut the text before every table header; return the pieces and the pieces of each array element."""
    lines = _lines(text)
    pieces = [""]
    entries: dict[tuple[str, int], list[int]] = {}
    counts: dict[str, int] = {}
    before = ""
    for line in lines:
        header = _header_path(line)
        # A line inside a multi-line string or array looks like a header, but the text before it is not complete.
        if header is not None and _is_toml(before):
            keys, is_element = header
            pieces.append("")
            name = keys[0]
            if is_element and len(keys) == 1:
                counts[name] = counts.get(name, 0) + 1
                entries[name, counts[name] - 1] = [len(pieces) - 1]
            elif name in counts:
                entries[name, counts[name] - 1].append(len(pieces) - 1)
        pieces[-1] += line
        before += line
    return pieces, entries


def _split_trivia(piece: str) -> tuple[str, str]:
    """Part a piece from the blank and comment lines at its end; they lead the next table."""
    lines = _lines(piece)
    end = len(lines)
    while end and _TRIVIA_RE.fullmatch(lines[end - 1]):
        end -= 1
    return "".join(lines[:end]), "".join(lines[end:])


def _edited(pieces: list[str], indexes: list[int], kind: str, old: Mirrored, new: Mirrored) -> None:
    """Change the keys of one table; a table that other tables interrupt is gathered at its first piece."""
    core, trivia = _split_trivia("".join(pieces[i] for i in indexes))
    document = tomlkit.parse(core)
    _sync(cast(Any, document)[kind][0], _fields(old), _fields(new))
    for index in indexes:
        pieces[index] = ""
    written = tomlkit.dumps(document)
    # The last table of a file can have no line end, and it can move before another table here.
    if indexes[0] < len(pieces) - 1 and not written.endswith("\n"):
        written += "\n"
    pieces[indexes[0]] = _line_ends(written, core)
    pieces[indexes[-1]] += trivia


def _new_table(kind: str, resource: Mirrored) -> str:
    document = tomlkit.document()
    array = tomlkit.aot()
    table = tomlkit.table()
    for key, value in _fields(resource).items():
        table[key] = _item(value)
    cast(Any, array).append(table)
    document[kind] = array
    return tomlkit.dumps(document)


def _holds(was: Mapping[str, Any], now: Mapping[str, Any], old: Mapping[str, Any], new: Mapping[str, Any]) -> bool:
    """Whether a table that was read back holds the change from old to new and keeps every other key."""
    for key in {*was, *now, *new}:
        before, after = old.get(key), new.get(key)
        if key == "content_file" and old.get("content") != new.get("content"):
            same = key not in now
        elif before == after:
            same = now.get(key) == was.get(key)
        elif now.get(key) == after:
            same = True
        else:
            # A sub-table keeps the text of the keys that did not change, such as a relative path.
            tables: list[object] = [was.get(key, {}), now.get(key), before or {}, after]
            same = all(isinstance(t, dict) for t in tables) and _holds(*cast(list[dict[str, Any]], tables))
        if not same:
            return False
    return True


def _holds_merged(
    text: str,
    result: str,
    changes: Mapping[tuple[str, int], tuple[dict[str, Any], dict[str, Any]]],
    additions: Mapping[str, list[dict[str, Any]]],
) -> bool:
    """Whether result is text with these changed and added tables, and nothing else.

    It compares the parsed tables, because a content file of the result cannot be read here.
    """
    if not _is_toml(result):
        return False
    before, after = tomllib.loads(text), tomllib.loads(result)
    for key in {*before, *after, *additions}:
        if key == "owner":
            if before.get(key) != after.get(key):
                return False
            continue
        was, now = _tables(before, key), _tables(after, key)
        added = additions.get(key, [])
        if len(now) != len(was) + len(added) or now[len(was) :] != added:
            return False
        for position, (table, written) in enumerate(zip(was, now, strict=False)):
            change = changes.get((key, position))
            if not (table == written if change is None else _holds(table, written, *change)):
                return False
    return True


def update_vibe_file(text: str | None, existing: Vibe | None, merged: Vibe) -> str:
    """The text of the vibe file that holds merged.

    existing is the vibe of text, and merged keeps its resources in order, with the new ones at the end. Only the
    tables of changed resources are touched, so comments, order and file references of the others stay.
    """
    if text is None:
        text = tomlkit.dumps({"owner": merged.owner})
    previous = () if existing is None else existing.resources
    pieces, entries = _segments(text)
    positions: dict[str, int] = {}
    changes: dict[tuple[str, int], tuple[dict[str, Any], dict[str, Any]]] = {}
    additions: dict[str, list[Mirrored]] = {}
    for number, resource in enumerate(merged.resources):
        kind = _kind(resource)
        position = positions.get(kind, 0)
        positions[kind] = position + 1
        old = previous[number] if number < len(previous) else None
        if old == resource:
            continue
        if not isinstance(resource, Mirrored) or (old is not None and not isinstance(old, Mirrored)):
            raise InvalidInputError(f"Cannot write {resource_id(resource)} to a vibe file")
        if old is None:
            additions.setdefault(kind, []).append(resource)
        elif (kind, position) in entries:
            changes[kind, position] = (_fields(old), _fields(resource))
            _edited(pieces, entries[kind, position], kind, old, resource)
        else:
            raise InvalidInputError(f"Cannot change {resource_id(resource)}: write it as a [[{kind}]] table")
    for kind, resources in additions.items():
        block = "".join("\n" + _new_table(kind, resource) for resource in resources)
        same = [index for (name, _), indexes in entries.items() if name == kind for index in indexes]
        index = max(same, default=len(pieces) - 1)
        core, trivia = _split_trivia(pieces[index]) if same else (pieces[index], "")
        if core and not core.endswith("\n"):
            block = "\n" + block
        pieces[index] = core + _line_ends(block, text) + trivia
    result = "".join(pieces)
    if additions and not _is_toml(result):
        raise InvalidInputError(
            f"Cannot add to this vibe file: write {', '.join(f'[[{k}]]' for k in additions)} tables"
        )
    added = {kind: [_fields(resource) for resource in resources] for kind, resources in additions.items()}
    if not _holds_merged(text, result, changes, added):
        raise InvalidInputError("Cannot write this vibe file safely: make the change by hand")
    return result


def user_vibe_path(env: Env) -> Path:
    """The vibe file of the user."""
    return env.config_dir() / "setmyvibe.toml"


def reader_for(files: FilesystemPort) -> Callable[[Path], bytes]:
    """The read function that the parser calls for a file that the vibe refers to."""

    def read(path: Path) -> bytes:
        data = files.read_bytes(path)
        if data is None:
            raise InvalidInputError(f"{path} does not exist")
        return data

    return read


def vibe_from_bytes(data: bytes | None, path: Path, *, home: Path, read: Callable[[Path], bytes]) -> Vibe:
    """Parse the bytes of the vibe file at path; None means that the file does not exist."""
    if data is None:
        raise InvalidInputError(f"No vibe file at {path}. Create it or pass vibe_file.")
    return parse_vibe_file(_decode(data, path), base=path.parent, home=home, read=read)
