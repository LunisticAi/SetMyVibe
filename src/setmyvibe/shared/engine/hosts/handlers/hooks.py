from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

from setmyvibe.contracts import (
    Edit,
    Hook,
    HookEvent,
    JsonValue,
    Location,
    Operation,
    Resource,
    ResourceKind,
    Selector,
    Strategy,
)
from setmyvibe.shared.engine.hosts.base import HostContext, Support, Target, Unsupported, shell_command

Entry = Callable[[Hook, str, HostContext], JsonValue]
PreEdits = Callable[[HostContext], tuple[Edit, ...]]


def _no_pre_edits(ctx: HostContext) -> tuple[Edit, ...]:
    return ()


def _no_notes(ctx: HostContext) -> tuple[str, ...]:
    return ()


def _command_targets(
    resource: Hook, ctx: HostContext, artifact_dir: Callable[[HostContext], Path]
) -> tuple[list[Target], str]:
    name = ctx.host.display_name
    if resource.command is None:
        raise Unsupported(f"{name} hooks need a command")
    targets: list[Target] = []
    argv = list(resource.command)
    artifact = resource.artifacts.get("*")
    if artifact is not None:
        path = artifact_dir(ctx) / ctx.owner / artifact.filename
        targets.append(
            Target(
                location=Location(strategy=Strategy.FILE, path=path),
                operation=Operation.WRITE_FILE,
                value=artifact.content,
            )
        )
        argv = [item.replace("{artifact}", str(path)) for item in argv]
    return targets, shell_command(argv, ctx.env.os)


def _supports_event(resource: Resource, ctx: HostContext, events: Mapping[HookEvent, str]) -> Support:
    if not isinstance(resource, Hook):
        return Support(False, "not a hook")
    if resource.event not in events:
        return Support(False, f"{ctx.host.display_name} has no {resource.event.value} hook event")
    return Support(True)


class DeclarativeHooks:
    kind = ResourceKind.HOOK

    def __init__(
        self,
        *,
        file: Callable[[HostContext], Path],
        events: Mapping[HookEvent, str],
        entry: Entry,
        artifact_dir: Callable[[HostContext], Path],
        pre_edits: PreEdits = _no_pre_edits,
        notes: Callable[[HostContext], tuple[str, ...]] = _no_notes,
        root: Selector = ("hooks",),
    ) -> None:
        self._file = file
        self._events = dict(events)
        self._entry = entry
        self._artifact_dir = artifact_dir
        self._pre_edits = pre_edits
        self._notes = notes
        self._root = root

    def supports(self, resource: Resource, ctx: HostContext) -> Support:
        return _supports_event(resource, ctx, self._events)

    def targets(self, resource: Resource, ctx: HostContext) -> tuple[Target, ...]:
        assert isinstance(resource, Hook)
        if resource.event not in self._events:
            raise Unsupported(f"{ctx.host.display_name} has no {resource.event.value} hook event")
        targets, command = _command_targets(resource, ctx, self._artifact_dir)
        targets.append(
            Target(
                location=Location(
                    strategy=Strategy.FILE, path=self._file(ctx), selector=(*self._root, self._events[resource.event])
                ),
                operation=Operation.LIST_ADD,
                value=self._entry(resource, command, ctx),
                pre_edits=self._pre_edits(ctx),
                notes=self._notes(ctx),
                shell_command=command,
            )
        )
        return tuple(targets)

    def decode(self, name: str, raw: JsonValue) -> Resource | None:
        return None


class NamedHooks:
    """One top-level key per hook: {"<owner>-<id>": {"<Event>": [entry]}}."""

    kind = ResourceKind.HOOK

    def __init__(
        self,
        *,
        file: Callable[[HostContext], Path],
        events: Mapping[HookEvent, str],
        entry: Entry,
        artifact_dir: Callable[[HostContext], Path],
    ) -> None:
        self._file = file
        self._events = dict(events)
        self._entry = entry
        self._artifact_dir = artifact_dir

    def supports(self, resource: Resource, ctx: HostContext) -> Support:
        return _supports_event(resource, ctx, self._events)

    def targets(self, resource: Resource, ctx: HostContext) -> tuple[Target, ...]:
        assert isinstance(resource, Hook)
        if resource.event not in self._events:
            raise Unsupported(f"{ctx.host.display_name} has no {resource.event.value} hook event")
        targets, command = _command_targets(resource, ctx, self._artifact_dir)
        targets.append(
            Target(
                location=Location(
                    strategy=Strategy.FILE, path=self._file(ctx), selector=(f"{ctx.owner}-{resource.id}",)
                ),
                operation=Operation.SET,
                value={self._events[resource.event]: [self._entry(resource, command, ctx)]},
                shell_command=command,
            )
        )
        return tuple(targets)

    def decode(self, name: str, raw: JsonValue) -> Resource | None:
        return None


class ArtifactHooks:
    kind = ResourceKind.HOOK

    def __init__(self, *, directory: Callable[[HostContext], Path], what: str) -> None:
        self._dir = directory
        self._what = what

    def supports(self, resource: Resource, ctx: HostContext) -> Support:
        if not isinstance(resource, Hook):
            return Support(False, "not a hook")
        if ctx.host.id not in resource.artifacts:
            return Support(False, f"{ctx.host.display_name} hooks need {self._what} artifact")
        return Support(True)

    def targets(self, resource: Resource, ctx: HostContext) -> tuple[Target, ...]:
        assert isinstance(resource, Hook)
        artifact = resource.artifacts.get(ctx.host.id)
        if artifact is None:
            raise Unsupported(f"{ctx.host.display_name} hooks need {self._what} artifact")
        path = self._dir(ctx) / f"{ctx.owner}-{resource.id}{Path(artifact.filename).suffix}"
        return (
            Target(
                location=Location(strategy=Strategy.FILE, path=path),
                operation=Operation.WRITE_FILE,
                value=artifact.content,
            ),
        )

    def decode(self, name: str, raw: JsonValue) -> Resource | None:
        return None
