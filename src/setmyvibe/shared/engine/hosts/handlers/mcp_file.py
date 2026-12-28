from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from setmyvibe.contracts import (
    JsonValue,
    Location,
    McpServer,
    Operation,
    Resource,
    ResourceKind,
    Selector,
    Strategy,
    Transport,
)
from setmyvibe.shared.engine.hosts.base import HostContext, Support, Target, shell_command

Encode = Callable[[McpServer, HostContext], tuple[JsonValue, tuple[str, ...]]]
Decode = Callable[[str, JsonValue], McpServer | None]


def merged_value(server: McpServer, value: JsonValue, ctx: HostContext) -> JsonValue:
    extra = server.host_options.get(ctx.host.id, {})
    if not extra:
        return value
    assert isinstance(value, dict)
    return {**value, **extra}


def shell_for(server: McpServer, value: JsonValue, ctx: HostContext) -> str | None:
    """The command that the agent runs, read from the entry that it keeps: host_options can change it."""
    if server.effective_transport is not Transport.STDIO or not isinstance(value, dict):
        return None
    command, args = value.get("command"), value.get("args")
    if command is None:
        return None
    argv = [str(item) for item in (command if isinstance(command, list) else [command])]
    if isinstance(args, list):
        argv.extend(str(item) for item in args)
    return shell_command(argv, ctx.env.os)


def check_server(resource: Resource, ctx: HostContext, name_re: re.Pattern[str]) -> Support:
    if not isinstance(resource, McpServer):
        return Support(False, f"{ctx.host.display_name} MCP handler got a {type(resource).__name__}")
    if not name_re.fullmatch(resource.name):
        return Support(False, f"{ctx.host.display_name} cannot store the name {resource.name!r}")
    return Support(True)


class McpInFile:
    kind = ResourceKind.MCP

    def __init__(
        self,
        file: Callable[[HostContext], Path],
        selector: Callable[[str], Selector],
        encode: Encode,
        decode: Decode,
        name_re: re.Pattern[str],
        listing_selector: Selector,
    ) -> None:
        self._file = file
        self._selector = selector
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
        location = Location(strategy=Strategy.FILE, path=self._file(ctx), selector=self._selector(resource.name))
        return (
            Target(
                location=location,
                operation=Operation.SET,
                value=value,
                notes=notes,
                shell_command=shell_for(resource, value, ctx),
            ),
        )

    def decode(self, name: str, raw: JsonValue) -> Resource | None:
        return self._decode(name, raw)

    def listing(self, ctx: HostContext) -> tuple[Path, Selector]:
        return self._file(ctx), self._listing_selector
