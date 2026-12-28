from __future__ import annotations

# Standalone fake host CLI used by tests. Standard library only.
import json
import os
import sys
from pathlib import Path
from typing import Any, cast


def _log(argv: list[str]) -> None:
    target = os.environ.get("SETMYVIBE_FAKE_CLI_LOG")
    if target:
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(json.dumps({"argv": argv, "cwd": Path.cwd().as_posix()}) + "\n")


def _claude_json() -> Path:
    override = os.environ.get("CLAUDE_CONFIG_DIR")
    if override:
        return Path(override) / ".claude.json"
    home = os.environ.get("USERPROFILE") if os.name == "nt" else os.environ.get("HOME")
    return Path(home or str(Path.home())) / ".claude.json"


def _load(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    return cast(dict[str, Any], json.loads(path.read_text(encoding="utf-8")))


def _store(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _servers(scope: str, data: dict[str, Any], *, create: bool) -> dict[str, Any] | None:
    if scope == "user":
        node = data
    elif scope == "local":
        projects = data.setdefault("projects", {}) if create else data.get("projects", {})
        key = Path.cwd().as_posix()
        if key not in projects:
            if not create:
                return None
            projects[key] = {}
        node = projects[key]
    else:
        raise SystemExit(f"unknown scope {scope}")
    if "mcpServers" not in node:
        if not create:
            return None
        node["mcpServers"] = {}
    return cast(dict[str, Any], node["mcpServers"])


def _scope_args(args: list[str]) -> tuple[str, list[str]]:
    scope = "local"
    rest: list[str] = []
    index = 0
    while index < len(args):
        if args[index] == "--scope":
            scope = args[index + 1]
            index += 2
        else:
            rest.append(args[index])
            index += 1
    return scope, rest


def _project_file() -> Path:
    return Path.cwd() / ".mcp.json"


def _as_claude_stores(value: object) -> object:
    """Claude Code 2.1.346 adds an empty "args" list after "command" to a stdio server without one."""
    if not isinstance(value, dict):
        return value
    entry = cast(dict[str, Any], value)
    if "command" not in entry or "args" in entry or entry.get("type", "stdio") != "stdio":
        return entry
    stored: dict[str, Any] = {}
    for key, item in entry.items():
        stored[key] = item
        if key == "command":
            stored["args"] = []
    return stored


def main(argv: list[str]) -> int:
    tool = argv[1]
    args = argv[2:]
    _log(argv[1:])
    fail = os.environ.get("SETMYVIBE_FAKE_CLI_FAIL")
    if fail and fail in " ".join(argv[1:]):
        sys.stderr.write("injected failure\n")
        return 1
    if args == ["--version"]:
        sys.stdout.write(f"{tool} 0.0.0-fake\n")
        return 0
    if tool != "claude" or not args or args[0] != "mcp":
        sys.stderr.write("unsupported command\n")
        return 2
    command = args[1]
    scope, rest = _scope_args(args[2:])
    path = _project_file() if scope == "project" else _claude_json()
    data = _load(path)
    if command == "add-json":
        name, raw = rest[0], rest[1]
        servers = data.setdefault("mcpServers", {}) if scope == "project" else _servers(scope, data, create=True)
        assert servers is not None
        if name in servers:
            sys.stderr.write(f"MCP server {name} already exists\n")
            return 1
        servers[name] = _as_claude_stores(json.loads(raw))
        _store(path, data)
        return 0
    if command == "remove":
        name = rest[0]
        servers = (
            cast(dict[str, Any], data.get("mcpServers", {}))
            if scope == "project"
            else _servers(scope, data, create=False)
        )
        if servers is None or name not in servers:
            sys.stderr.write(f"No MCP server found with name: {name}\n")
            return 1
        del servers[name]
        if scope == "local" and not servers:
            projects = cast(dict[str, Any], data.get("projects", {}))
            node = cast(dict[str, Any], projects.get(Path.cwd().as_posix(), {}))
            node.pop("mcpServers", None)
            if not node:
                projects.pop(Path.cwd().as_posix(), None)
        _store(path, data)
        return 0
    if command == "get":
        name = rest[0]
        for candidate in ("local", "project", "user"):
            file = _project_file() if candidate == "project" else _claude_json()
            current = _load(file)
            found = (
                cast(dict[str, Any], current.get("mcpServers", {}))
                if candidate == "project"
                else _servers(candidate, current, create=False)
            )
            if found is not None and name in found:
                sys.stdout.write(json.dumps(found[name]) + "\n")
                return 0
        sys.stderr.write(f"No MCP server found with name: {name}\n")
        return 1
    sys.stderr.write("unsupported command\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
