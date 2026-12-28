from __future__ import annotations

from collections.abc import Callable

from setmyvibe.contracts import JsonValue, Resource, ResourceKind
from setmyvibe.shared.engine.hosts.base import HostContext, ResourceHandler, Support, Target


class ScopedHandler:
    """Delegates every call to the handler that fits the scope of the context."""

    def __init__(
        self, kind: ResourceKind, select: Callable[[HostContext], ResourceHandler], decoder: ResourceHandler
    ) -> None:
        self.kind = kind
        self._select = select
        self._decoder = decoder

    def supports(self, resource: Resource, ctx: HostContext) -> Support:
        return self._select(ctx).supports(resource, ctx)

    def targets(self, resource: Resource, ctx: HostContext) -> tuple[Target, ...]:
        return self._select(ctx).targets(resource, ctx)

    def decode(self, name: str, raw: JsonValue) -> Resource | None:
        return self._decoder.decode(name, raw)

    def for_context(self, ctx: HostContext) -> ResourceHandler:
        return self._select(ctx)
