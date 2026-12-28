"""Turn the plain arguments of an operation into selections, scopes, and kinds."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from setmyvibe.contracts import USER, InvalidInputError, Scope, ScopeKind
from setmyvibe.shared.engine.hosts.registry import HostSelection
from setmyvibe.shared.engine.vibe_file import resolve_path

ScopeName = Literal["user", "project", "local"]


def scope_for(scope: ScopeName, project: str | None, *, workspace: Path, home: Path) -> Scope:
    """The scope of an operation. A project path is read from the side of the caller: its folder and its home."""
    if scope == "user":
        if project is not None:
            raise InvalidInputError("--project needs --scope project or --scope local")
        return USER
    folder = (resolve_path(project, home=home, base=workspace) if project else workspace).resolve()
    return Scope(kind=ScopeKind.PROJECT, project=folder, variant="local" if scope == "local" else None)


def host_selection(hosts: Sequence[str] | None, default: HostSelection) -> HostSelection:
    if not hosts:
        return default
    if len(hosts) == 1 and hosts[0] in ("installed", "all"):
        return "installed" if hosts[0] == "installed" else "all"
    return list(hosts)
