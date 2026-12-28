from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from setmyvibe.contracts import JsonValue, Location, McpServer, Operation, Resource, ResourceKind, Selector, Strategy
from setmyvibe.shared.engine.hosts.base import CliCommands, HostContext, Support, Target, Unsupported
from setmyvibe.shared.engine.hosts.handlers.mcp_file import (
    Decode,
    Encode,
    McpInFile,
    check_server,
    merged_value,
    shell_for,
)


class McpViaCli:
    kind = ResourceKind.MCP

    def __init__(
        self,
        *,
        executable: str,
        observe_file: Callable[[HostContext], Path],
        observe_selector: Callable[[str, HostContext], Selector],
        commands: Callable[[str, HostContext], CliCommands],
        fallback: McpInFile,
        encode: Encode,
        decode: Decode,
        name_re: re.Pattern[str],
        listing_selector: Selector,
    ) -> None:
        self._executable = executable
        self._observe_file = observe_file
        self._observe_selector = observe_selector
        self._commands = commands
        self._fallback = fallback
        self._encode = encode
        self._decode = decode
        self._name_re = name_re
        self._listing_selector = listing_selector

    def supports(self, resource: Resource, ctx: HostContext) -> Support:
        return check_server(resource, ctx, self._name_re)

    def targets(self, resource: Resource, ctx: HostContext) -> tuple[Target, ...]:
        assert isinstance(resource, McpServer)
        value, notes = self._encode(resource, ctx)
        value = merged_value(resource, value, ctx)
        found = ctx.probe.which(self._executable) is not None
        running = ctx.probe.running(self._executable)
        if found:
            location = Location(
                strategy=Strategy.CLI,
                path=self._observe_file(ctx),
                selector=self._observe_selector(resource.name, ctx),
            )
            return (
                Target(
                    location=location,
                    operation=Operation.CLI_SET,
                    value=value,
                    cli=self._commands(resource.name, ctx),
                    notes=notes,
                    shell_command=shell_for(resource, value, ctx),
                ),
            )
        if running:
            raise Unsupported(f"{self._executable} is running but its executable is not on PATH; stop it or fix PATH")
        fallback_targets = self._fallback.targets(resource, ctx)
        path = fallback_targets[0].location.path
        extra = f"{self._executable} not found and not running: editing {path} directly"
        return tuple(
            Target(
                location=t.location,
                operation=t.operation,
                value=t.value,
                notes=(*t.notes, extra),
                shell_command=t.shell_command,
            )
            for t in fallback_targets
        )

    def decode(self, name: str, raw: JsonValue) -> Resource | None:
        return self._decode(name, raw)

    def listing(self, ctx: HostContext) -> tuple[Path, Selector]:
        return self._observe_file(ctx), self._listing_selector
