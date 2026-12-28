from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from setmyvibe.contracts import (
    InvalidInputError,
    JsonValue,
    Location,
    MergeRule,
    Operation,
    RawSetting,
    Resource,
    ResourceKind,
    Selector,
    Setting,
    Strategy,
)
from setmyvibe.shared.engine.hosts.base import HostContext, Support, Target, Unsupported


def _noop(value: JsonValue) -> None:
    return None


@dataclass(frozen=True, slots=True, kw_only=True)
class TypedSetting:
    file_alias: str
    selector: Selector
    merge: MergeRule
    validate: Callable[[JsonValue], None] = _noop


def _merge_targets(
    ctx: HostContext, alias: str, selector: Selector, merge: MergeRule, value: JsonValue, note: str | None
) -> tuple[Target, ...]:
    files = ctx.host.files(ctx)
    if alias not in files:
        raise Unsupported(f"{ctx.host.display_name} has no file alias {alias}")
    path = files[alias]
    notes = (note,) if note else ()
    if merge is MergeRule.LIST_ADD:
        if not isinstance(value, list):
            raise InvalidInputError("a list-add setting needs a list value")
        return tuple(
            Target(
                location=Location(strategy=Strategy.FILE, path=path, selector=selector),
                operation=Operation.LIST_ADD,
                value=item,
                notes=notes,
            )
            for item in value
        )
    if merge is MergeRule.MAP_SET:
        if not isinstance(value, dict):
            raise InvalidInputError("a map-set setting needs a mapping value")
        return tuple(
            Target(
                location=Location(strategy=Strategy.FILE, path=path, selector=(*selector, key)),
                operation=Operation.SET,
                value=item,
                notes=notes,
            )
            for key, item in value.items()
        )
    return (
        Target(
            location=Location(strategy=Strategy.FILE, path=path, selector=selector),
            operation=Operation.SET,
            value=value,
            notes=notes,
        ),
    )


class TypedSettings:
    kind = ResourceKind.SETTING

    def __init__(self, table: Mapping[str, TypedSetting]) -> None:
        self._table = dict(table)

    def supports(self, resource: Resource, ctx: HostContext) -> Support:
        if not isinstance(resource, Setting):
            return Support(False, "not a setting")
        if resource.key not in self._table:
            return Support(False, f"{ctx.host.display_name} has no typed setting {resource.key}")
        return Support(True)

    def targets(self, resource: Resource, ctx: HostContext) -> tuple[Target, ...]:
        assert isinstance(resource, Setting)
        spec = self._table.get(resource.key)
        if spec is None:
            raise Unsupported(f"{ctx.host.display_name} has no typed setting {resource.key}")
        spec.validate(resource.value)
        return _merge_targets(ctx, spec.file_alias, spec.selector, spec.merge, resource.value, None)

    def decode(self, name: str, raw: JsonValue) -> Resource | None:
        return None


class RawSettings:
    kind = ResourceKind.RAW_SETTING

    def supports(self, resource: Resource, ctx: HostContext) -> Support:
        if not isinstance(resource, RawSetting):
            return Support(False, "not a raw setting")
        if resource.file not in ctx.host.files(ctx):
            return Support(False, f"{ctx.host.display_name} has no file alias {resource.file}")
        return Support(True)

    def targets(self, resource: Resource, ctx: HostContext) -> tuple[Target, ...]:
        assert isinstance(resource, RawSetting)
        return _merge_targets(ctx, resource.file, resource.selector, resource.merge, resource.value, "raw setting")

    def decode(self, name: str, raw: JsonValue) -> Resource | None:
        return None


RAW_SETTINGS = RawSettings()
