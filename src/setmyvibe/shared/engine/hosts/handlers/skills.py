from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

from setmyvibe.contracts import (
    Env,
    InstallMode,
    JsonValue,
    Location,
    Operation,
    Resource,
    ResourceKind,
    Scope,
    ScopeKind,
    Skill,
    Strategy,
    ToolProbe,
    TreeSpec,
)
from setmyvibe.shared.engine.hosts.base import Host, HostContext, Support, Target
from setmyvibe.shared.engine.skill_syntax import STANDARD_SYNTAX, SkillSyntax


def default_install_mode(scope: Scope) -> InstallMode:
    """A project copy is committed with the repository, so it must not depend on the machine: copy there."""
    if scope.kind is ScopeKind.PROJECT and scope.variant is None:
        return InstallMode.COPY
    return InstallMode.SYMLINK


class SkillFolders:
    kind = ResourceKind.SKILL

    def __init__(
        self,
        write: Callable[[HostContext], Path],
        reads: Callable[[HostContext], tuple[Path, ...]],
        *,
        syntax: SkillSyntax = STANDARD_SYNTAX,
        allows_symlinks: bool = True,
    ) -> None:
        self._write = write
        self._reads = reads
        self.syntax = syntax
        self.allows_symlinks = allows_symlinks

    def write_root(self, ctx: HostContext) -> Path:
        return self._write(ctx)

    def read_roots(self, ctx: HostContext) -> tuple[Path, ...]:
        return self._reads(ctx)

    def supports(self, resource: Resource, ctx: HostContext) -> Support:
        return Support(isinstance(resource, Skill))

    def targets(self, resource: Resource, ctx: HostContext) -> tuple[Target, ...]:
        assert isinstance(resource, Skill)
        source = resource.sources.get(ctx.host.id, resource.source)
        dest = self._write(ctx) / resource.id
        mode = resource.install_mode or default_install_mode(ctx.scope)
        store = ctx.env.skill_store_entry(ctx.owner, resource.id, dest) if mode is InstallMode.SYMLINK else None
        return (
            Target(
                location=Location(strategy=Strategy.TREE, path=dest),
                operation=Operation.PLACE_TREE,
                value=TreeSpec(source=source, mode=mode, store=store),
                reads=self._reads(ctx),
            ),
        )

    def decode(self, name: str, raw: JsonValue) -> Resource | None:
        return None


def skill_folder_readers(
    hosts: Sequence[Host], *, scope: Scope, env: Env, probe: ToolProbe
) -> dict[Path, tuple[str, ...]]:
    """Each skill folder of the scope, with the ids of the hosts that read it, in host order."""
    readers: dict[Path, list[str]] = {}
    for host in hosts:
        handler = host.handler(ResourceKind.SKILL)
        if not isinstance(handler, SkillFolders) or (scope.variant is not None and scope.variant not in host.variants):
            continue
        ctx = HostContext(host=host, env=env, scope=scope, owner="", root=host.root(env), probe=probe)
        for folder in dict.fromkeys((handler.write_root(ctx), *handler.read_roots(ctx))):
            readers.setdefault(folder, []).append(host.id)
    return {folder: tuple(ids) for folder, ids in readers.items()}
