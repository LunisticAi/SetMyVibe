from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from setmyvibe.contracts import (
    Instructions,
    InstructionsMode,
    JsonValue,
    Location,
    Operation,
    Resource,
    ResourceKind,
    Strategy,
)
from setmyvibe.shared.engine.hosts.base import HostContext, Support, Target, Unsupported


class MarkdownInstructions:
    kind = ResourceKind.INSTRUCTIONS

    def __init__(self, *, file: Callable[[HostContext], Path | None], unsupported_reason: str) -> None:
        self._file = file
        self._reason = unsupported_reason

    def path(self, ctx: HostContext) -> Path | None:
        return self._file(ctx)

    def supports(self, resource: Resource, ctx: HostContext) -> Support:
        if not isinstance(resource, Instructions):
            return Support(False, "not instructions")
        if self._file(ctx) is None:
            return Support(False, self._reason)
        return Support(True)

    def targets(self, resource: Resource, ctx: HostContext) -> tuple[Target, ...]:
        assert isinstance(resource, Instructions)
        path = self._file(ctx)
        if path is None:
            raise Unsupported(self._reason)
        if resource.mode is InstructionsMode.FILE:
            return (
                Target(
                    location=Location(strategy=Strategy.FILE, path=path),
                    operation=Operation.WRITE_FILE,
                    value=resource.content.encode("utf-8"),
                ),
            )
        return (
            Target(
                location=Location(strategy=Strategy.FILE, path=path, selector=("block", f"{ctx.owner}/{resource.id}")),
                operation=Operation.BLOCK_SET,
                value=resource.content,
                position=resource.position,
            ),
        )

    def decode(self, name: str, raw: JsonValue) -> Resource | None:
        return None
