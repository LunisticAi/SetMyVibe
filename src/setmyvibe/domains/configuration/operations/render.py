"""Render the entry that one agent keeps for each MCP server of a vibe, without a write."""

from __future__ import annotations

from pathlib import Path

from setmyvibe.contracts import (
    Env,
    InvalidInputError,
    JsonValue,
    ResourceKind,
    Scope,
    Vibe,
    resource_id,
    resource_kind,
)
from setmyvibe.shared.engine.hosts.base import Host, HostContext, Unsupported


class _EncodeOnlyProbe:
    """No agent executable is found and none runs, so each host encodes the entry of its file.

    The result does not depend on what is installed or running on this machine.
    """

    def which(self, name: str) -> Path | None:
        return None

    def running(self, name: str) -> bool:
        return False

    def exists(self, path: Path) -> bool:
        return False

    def version(self, executable: Path, args: tuple[str, ...]) -> str | None:
        return None


def render_entries(vibe: Vibe, host: Host, *, scope: Scope, env: Env) -> list[dict[str, JsonValue]]:
    """One entry for each MCP server of the vibe: where the host keeps it, and its value in the host's shape."""
    others = [resource_id(r) for r in vibe.resources if resource_kind(r) is not ResourceKind.MCP]
    if others:
        raise InvalidInputError(f"render shows MCP servers only, not: {', '.join(others)}")
    ctx = HostContext(host=host, env=env, scope=scope, owner=vibe.owner, root=host.root(env), probe=_EncodeOnlyProbe())
    handler = host.handler(ResourceKind.MCP)
    entries: list[dict[str, JsonValue]] = []
    for resource in vibe.resources:
        try:
            support = handler.supports(resource, ctx)
            if not support.ok:
                raise Unsupported(support.reason or "unsupported")
            target = handler.targets(resource, ctx)[0]
        except Unsupported as exc:
            raise InvalidInputError(f"{host.display_name}: {exc.reason}") from exc
        if isinstance(target.value, bytes) or not isinstance(target.value, (dict, list, str, int, float, bool)):
            raise InvalidInputError(f"{host.display_name} keeps no JSON entry for {resource_id(resource)}")
        entries.append(
            {
                "resource_id": resource_id(resource),
                "location": {
                    "strategy": target.location.strategy.value,
                    "path": target.location.path.as_posix(),
                    "selector": list(target.location.selector),
                },
                "value": target.value,
            }
        )
    return entries
