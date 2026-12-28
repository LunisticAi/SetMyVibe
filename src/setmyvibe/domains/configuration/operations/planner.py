from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import cast

from setmyvibe.contracts import (
    CliSpec,
    CodecError,
    Edit,
    Env,
    InstallMode,
    InvalidInputError,
    JsonValue,
    Location,
    Operation,
    PathEscapeError,
    RawSetting,
    Resource,
    ResourceKind,
    Scope,
    ScopeKind,
    Services,
    Setting,
    Skill,
    Strategy,
    TreeSpec,
    Vibe,
    record_store,
    resource_id,
    resource_kind,
)
from setmyvibe.domains.configuration.contracts import Change, ChangeStatus, Plan
from setmyvibe.domains.configuration.engine.markers import MARKER_NAME, Marker, marker_bytes, parse_marker
from setmyvibe.domains.configuration.engine.paths import ensure_inside
from setmyvibe.domains.configuration.operations.ledger import Ledger, LedgerRecord, RecordKey
from setmyvibe.domains.configuration.operations.observe import Observed, desired_hash_of, observe_location
from setmyvibe.domains.configuration.operations.skill_conversion import Reader, convert_skill
from setmyvibe.shared.engine.codecs import codec_for
from setmyvibe.shared.engine.codecs.markdown import MarkdownDocument
from setmyvibe.shared.engine.hashing import Missing, canonical_json, content_hash
from setmyvibe.shared.engine.hosts.base import Host, HostContext, Target, Unsupported
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders, skill_folder_readers
from setmyvibe.shared.engine.hosts.registry import HostSelection, detect_hosts, resolve_selection
from setmyvibe.shared.engine.skill_syntax import STANDARD_SYNTAX, SkillSyntax


@dataclass(slots=True)
class _Entry:
    resource: Resource
    rid: str
    kind: ResourceKind
    host_ids: list[str]
    ctx: HostContext
    target: Target
    slot: int
    notes: list[str] = field(default_factory=list[str])


def _display(value: JsonValue | bytes | TreeSpec | None) -> JsonValue:
    if isinstance(value, bytes):
        # A text file is shown as text, so that the preview holds the code that apply installs.
        if b"\x00" not in value:
            try:
                return value.decode("utf-8")
            except UnicodeDecodeError:
                pass
        return {"bytes": len(value), "sha256": content_hash(value)}
    if isinstance(value, TreeSpec):
        shown: dict[str, JsonValue] = {
            "source": value.source.as_posix(),
            "mode": value.mode.value,
            "store": value.store.as_posix() if value.store else None,
        }
        if value.overrides:
            shown["converted"] = [rel for rel, _ in value.overrides]
        return shown
    return value


def _blocked(owner: str, rid: str, kind: ResourceKind, host_id: str, scope: Scope, root: Path, reason: str) -> Change:
    return Change(
        owner=owner,
        resource_id=rid,
        kind=kind,
        host_ids=(host_id,),
        scope=scope,
        location=Location(strategy=Strategy.FILE, path=root),
        status=ChangeStatus.BLOCKED,
        reason=reason,
    )


def _applies(resource: Resource, host: Host, host_ids: Collection[str]) -> bool:
    if resource.hosts is not None and host.id not in resource.hosts:
        return False
    if isinstance(resource, RawSetting):
        return resource.host == host.id
    if isinstance(resource, Setting):
        prefix = resource.key.split(".", 1)[0]
        return prefix == host.id or prefix not in host_ids
    return True


def _static_hints(target: Target, services: Services) -> dict[str, JsonValue]:
    hints: dict[str, JsonValue] = {}
    op = target.operation
    if op is Operation.LIST_ADD:
        hints["item"] = cast(JsonValue, target.value)
    elif op is Operation.PLACE_TREE:
        spec = cast(TreeSpec, target.value)
        files: dict[str, JsonValue] = {}
        if spec.mode is InstallMode.COPY and spec.source.is_dir():
            files = {k: v for k, v in services.files.tree_files(spec.source, spec.overrides).items()}
        hints.update(
            {
                "mode": spec.mode.value,
                "target": (spec.store or spec.source).as_posix(),
                "source": spec.source.as_posix(),
                "store": spec.store.as_posix() if spec.store else "",
                "files": files,
            }
        )
    elif op is Operation.CLI_SET and target.cli is not None:
        value = cast(JsonValue, target.value)
        set_spec = target.cli.set_argv(value)
        delete_spec = target.cli.delete_argv()
        hints.update(
            {
                "value": value,
                "set_argv": list(set_spec.argv),
                "set_cwd": set_spec.cwd.as_posix() if set_spec.cwd else None,
                "delete_argv": list(delete_spec.argv),
                "delete_cwd": delete_spec.cwd.as_posix() if delete_spec.cwd else None,
            }
        )
    return hints


def _check_target(ctx: HostContext, target: Target, services: Services) -> str | None:
    roots = (*ctx.host.write_roots(ctx), ctx.env.home / ".agents")
    path = target.location.path
    probe_path = path.parent if target.location.strategy is Strategy.TREE else path
    for root in roots:
        try:
            ensure_inside(root, probe_path)
            break
        except PathEscapeError:
            continue
    else:
        return f"{path} is outside the allowed folders of {ctx.host.display_name}"
    if isinstance(target.value, TreeSpec):
        return _check_skill_source(ctx, target.value.source, services)
    return None


def _through_link(target: Target, services: Services) -> Target | str:
    """Move a file target behind a symbolic link to the file that the link names; the link stays.

    The ledger, the backups, status, and remove then work on that file, and agents whose files link to one
    file share one entry. The file can be outside the agent folders: the link inside them is the user's setup.
    """
    link = target.location.path
    if target.location.strategy is not Strategy.FILE:
        return target
    try:
        real = services.files.write_destination(link)
    except InvalidInputError as error:
        return str(error)
    if real == link:
        return target
    pre_edits = tuple(
        replace(edit, location=replace(edit.location, path=real)) if edit.location.path == link else edit
        for edit in target.pre_edits
    )
    return replace(
        target,
        location=replace(target.location, path=real),
        pre_edits=pre_edits,
        notes=(*target.notes, f"writes through the link {link} to {real}"),
    )


def _check_skill_source(ctx: HostContext, source: Path, services: Services) -> str | None:
    if not ctx.probe.exists(source):
        return f"{source} does not exist"
    if not ctx.probe.exists(source / "SKILL.md"):
        return f"{source} has no SKILL.md"
    if source.is_relative_to(ctx.env.skill_store_dir()):
        return f"{source} is inside the SetMyVibe skill store; declare the original folder"
    try:
        services.files.tree_files(source)
    except InvalidInputError as error:
        return str(error)
    return None


def _real_place(path: Path) -> Path:
    """The path with its folder resolved. A link at the path itself is a placed skill, so it is not followed."""
    return path.parent.resolve(strict=False) / path.name


def _reads_folder(target: Target, folder: Path) -> bool:
    """True when the host of the target finds a skill in the folder, directly or through a linked folder."""
    real = folder.resolve(strict=False)
    return any(real == read.resolve(strict=False) for read in (target.location.path.parent, *target.reads))


def _records_at(ledger: Ledger, location: Location) -> list[LedgerRecord]:
    """The records of a location; a skill folder that is reached through a link is the same location."""
    if location.strategy is not Strategy.TREE:
        return list(ledger.at_location(location.key()))
    place = _real_place(location.path)
    return [r for r in ledger.records if r.strategy == Strategy.TREE.value and _real_place(Path(r.path)) == place]


def _merge_key(target: Target) -> str:
    if target.operation is Operation.PLACE_TREE:
        return f"tree:{_real_place(target.location.path).as_posix()}"
    key = f"{target.location.key()}|{target.operation.value}"
    if target.operation is Operation.LIST_ADD:
        key += "|" + content_hash(cast(JsonValue, target.value))
    return key


def _same_value(a: Target, b: Target) -> bool:
    if a.operation is not b.operation:
        return False
    if isinstance(a.value, TreeSpec) or isinstance(b.value, TreeSpec):
        return a.value == b.value
    if isinstance(a.value, bytes) or isinstance(b.value, bytes):
        return a.value == b.value
    return canonical_json(a.value) == canonical_json(b.value)


def _collect(
    vibe_owner: str,
    resources: Sequence[Resource],
    selected: Sequence[Host],
    hosts: Sequence[Host],
    scope: Scope,
    env: Env,
    services: Services,
    configurable: frozenset[str],
) -> list[_Entry | Change]:
    """Plan each resource for the selected hosts.

    A skill is planned for every host, and the result keeps only what involves a selected host: hosts that read
    one skill folder share its entry, so a filtered plan installs where the full plan does and lists every reader.
    Each skill entry is converted for all its readers before the filter, so both plans place the same content.
    """
    ordered: list[_Entry | Change] = []
    by_key: dict[str, _Entry] = {}
    slots: dict[tuple[str, str], int] = {}
    all_ids = {h.id for h in hosts}
    selected_ids = {h.id for h in selected}
    for resource in resources:
        rid = resource_id(resource)
        kind = resource_kind(resource)
        resource_entries: list[_Entry] = []
        planned: list[_Entry | Change] = []
        requests: dict[str, Target] = {}
        for host in hosts if kind is ResourceKind.SKILL else selected:
            if not _applies(resource, host, all_ids):
                continue
            ctx = HostContext(
                host=host, env=env, scope=scope, owner=vibe_owner, root=host.root(env), probe=services.processes
            )
            if scope.variant is not None and scope.variant not in host.variants:
                planned.append(
                    _blocked(
                        vibe_owner,
                        rid,
                        kind,
                        host.id,
                        scope,
                        ctx.root,
                        f"{host.display_name} has no {scope.variant} scope",
                    )
                )
                continue
            handler = host.handler(kind)
            try:
                support = handler.supports(resource, ctx)
            except Unsupported as exc:
                planned.append(_blocked(vibe_owner, rid, kind, host.id, scope, ctx.root, exc.reason))
                continue
            if not support.ok:
                planned.append(
                    _blocked(vibe_owner, rid, kind, host.id, scope, ctx.root, support.reason or "unsupported")
                )
                continue
            try:
                targets = handler.targets(resource, ctx)
            except Unsupported as exc:
                planned.append(_blocked(vibe_owner, rid, kind, host.id, scope, ctx.root, exc.reason))
                continue
            problem = next((p for p in (_check_target(ctx, t, services) for t in targets) if p), None)
            if problem is None:
                followed = [_through_link(t, services) for t in targets]
                problem = next((p for p in followed if isinstance(p, str)), None)
                targets = tuple(t for t in followed if not isinstance(t, str))
            if problem is not None:
                planned.append(_blocked(vibe_owner, rid, kind, host.id, scope, ctx.root, problem))
                continue
            if kind is ResourceKind.SKILL:
                requests.update((host.id, t) for t in targets)
            for target in targets:
                merged = _merge_target(host, ctx, resource, rid, kind, target, resource_entries, by_key, slots, planned)
                if merged is not None:
                    planned.append(merged)
                    resource_entries.append(merged)
        if kind is ResourceKind.SKILL:
            _add_readers(resource_entries, requests, [h.id for h in hosts])
            planned = _convert_skills(planned, hosts, configurable)
            planned = _resolve_skill_modes(planned, hosts, configurable, frozenset(selected_ids), services)
            planned = _mark_project_copies(planned, scope, vibe_owner, services)
            planned = [item for item in planned if selected_ids.intersection(item.host_ids)]
        ordered.extend(planned)
    return ordered


def _skill_syntax(host: Host) -> SkillSyntax:
    handler = host.handler(ResourceKind.SKILL)
    return handler.syntax if isinstance(handler, SkillFolders) else STANDARD_SYNTAX


def _convert_skills(
    planned: Sequence[_Entry | Change], hosts: Sequence[Host], configurable: frozenset[str]
) -> list[_Entry | Change]:
    """Give each skill entry the content that the hosts of its folder understand, or block it."""
    by_id = {host.id: host for host in hosts}
    known = tuple(dict.fromkeys(_skill_syntax(host) for host in hosts))
    result: list[_Entry | Change] = []
    for item in planned:
        if isinstance(item, Change) or item.target.operation is not Operation.PLACE_TREE:
            result.append(item)
            continue
        spec = cast(TreeSpec, item.target.value)
        readers = [Reader(h, _skill_syntax(by_id[h]), h in configurable) for h in item.host_ids]
        conversion = convert_skill(spec.source, cast(Skill, item.resource).id, readers, known)
        if conversion.blocked is not None:
            result.append(
                Change(
                    owner=item.ctx.owner,
                    resource_id=item.rid,
                    kind=item.kind,
                    host_ids=tuple(item.host_ids),
                    scope=item.ctx.scope,
                    location=item.target.location,
                    status=ChangeStatus.BLOCKED,
                    reason=conversion.blocked,
                    notes=conversion.notes,
                )
            )
            continue
        item.target = replace(item.target, value=replace(spec, overrides=conversion.overrides))
        item.notes.extend(conversion.notes)
        result.append(item)
    return result


def _allows_symlinks(host: Host) -> bool:
    handler = host.handler(ResourceKind.SKILL)
    return handler.allows_symlinks if isinstance(handler, SkillFolders) else True


def _resolve_skill_modes(
    planned: Sequence[_Entry | Change],
    hosts: Sequence[Host],
    configurable: frozenset[str],
    selected_ids: frozenset[str],
    services: Services,
) -> list[_Entry | Change]:
    """Install a skill as a copy when a host that reads its folder cannot follow symbolic links.

    Every configurable or selected reader counts, so a filtered plan and a full plan place the same content.
    A copy is also the mode when the operating system cannot create a symbolic link at the destination.
    """
    by_id = {host.id: host for host in hosts}
    active = configurable | selected_ids
    result: list[_Entry | Change] = []
    for item in planned:
        if isinstance(item, Change) or item.target.operation is not Operation.PLACE_TREE:
            result.append(item)
            continue
        spec = cast(TreeSpec, item.target.value)
        if spec.mode is InstallMode.SYMLINK:
            refusing = [by_id[h].display_name for h in item.host_ids if h in active and not _allows_symlinks(by_id[h])]
            note = None
            if refusing:
                note = f"copy ({', '.join(refusing)} cannot read symlinked skills)"
            elif not services.files.can_symlink(item.target.location.path.parent):
                note = "copy (symbolic links are not available)"
            if note is not None:
                copied = TreeSpec(source=spec.source, mode=InstallMode.COPY, overrides=spec.overrides)
                item.target = replace(item.target, value=copied)
                item.notes.append(note)
        result.append(item)
    return result


SOURCE_NOTE = "the destination is the source"


def _is_source(location: Location, source: Path, store: Path | None = None) -> bool:
    """True when a skill destination is its declared source folder, such as a committed .agents/skills folder.

    The last component is compared without following it: a link at the destination that points to the source is a
    placed link, not the source. store is the folder that a placed link points to.
    """

    path = location.path
    if _real_place(path) == _real_place(source):
        return True
    # The source can be a link to the destination: then the destination holds the only copy.
    if store is not None and source.is_symlink() and source.resolve(strict=False) == store.resolve(strict=False):
        return True
    return not path.is_symlink() and path.is_dir() and path.resolve() == source.resolve(strict=False)


def _mark_project_copies(
    planned: Sequence[_Entry | Change], scope: Scope, owner: str, services: Services
) -> list[_Entry | Change]:
    """Add the ownership marker to each copy at project scope; it becomes part of the desired content."""
    if scope.kind is not ScopeKind.PROJECT:
        return list(planned)
    for item in planned:
        if isinstance(item, Change) or item.target.operation is not Operation.PLACE_TREE:
            continue
        spec = cast(TreeSpec, item.target.value)
        if spec.mode is not InstallMode.COPY or _is_source(item.target.location, spec.source):
            continue
        overrides = (*spec.overrides, (MARKER_NAME, None))
        files = services.files.tree_hash(spec.source, overrides) if spec.source.is_dir() else ""
        marker = marker_bytes(Marker(owner=owner, skill=cast(Skill, item.resource).id, files=files))
        marked = sorted((*spec.overrides, (MARKER_NAME, marker)), key=lambda override: override[0])
        item.target = replace(item.target, value=replace(spec, overrides=tuple(marked)))
    return list(planned)


def _source_change(entry: _Entry, owner: str, scope: Scope) -> Change | None:
    """A skill whose destination is its declared source: keep it, own nothing, never place or delete it."""
    target = entry.target
    if target.operation is not Operation.PLACE_TREE:
        return None
    spec = cast(TreeSpec, target.value)
    if not _is_source(target.location, spec.source):
        return None
    return Change(
        owner=owner,
        resource_id=entry.rid,
        kind=entry.kind,
        host_ids=tuple(entry.host_ids),
        scope=scope,
        location=target.location,
        status=ChangeStatus.KEEP,
        notes=(SOURCE_NOTE, *(n for n in entry.notes if not n.startswith("copy ("))),
        slot=entry.slot,
        unowned=True,
    )


def _marker_removals(
    vibe: Vibe,
    selected: Sequence[Host],
    hosts: Sequence[Host],
    scope: Scope,
    ledger: Ledger,
    planned: Collection[Path],
    take_over: Collection[str],
    env: Env,
    services: Services,
) -> list[Change]:
    """Remove the project copies that a marker gives to the owner and that the vibe no longer has.

    A copy without a ledger record is found by its marker, so a fresh clone or a moved checkout prunes too.
    A folder without a marker, or with the marker of another owner, is never touched. A copy whose files no longer
    match its marker changed outside setmyvibe: it is a conflict.
    """
    if scope.kind is not ScopeKind.PROJECT:
        return []
    wanted = {resource_id(r) for r in vibe.resources}
    selected_ids = {h.id for h in selected}
    recorded = {_real_place(r.location().path) for r in ledger.records if r.strategy == Strategy.TREE.value}
    changes: list[Change] = []
    folders = skill_folder_readers(hosts, scope=scope, env=env, probe=services.processes)
    for folder, readers in folders.items():
        if not selected_ids.intersection(readers) or not folder.is_dir() or folder.is_symlink():
            continue
        for child in sorted(folder.iterdir()):
            location = Location(strategy=Strategy.TREE, path=child)
            if (
                child.is_symlink()
                or not child.is_dir()
                or _real_place(child) in planned
                or _real_place(child) in recorded
            ):
                continue
            data = services.files.read_bytes(child / MARKER_NAME)
            marker = parse_marker(data) if data is not None else None
            if marker is None or marker.owner != vibe.owner or f"skill:{marker.skill}" in wanted:
                continue
            rid = f"skill:{marker.skill}"
            try:
                current = services.files.tree_hash(child, ((MARKER_NAME, None),), links=True)
                files = services.files.tree_files(child, links=True)
            except InvalidInputError:
                continue
            hints: dict[str, JsonValue] = {"mode": "copy", "target": "", "store": "", "files": dict(files)}
            change = Change(
                owner=vibe.owner,
                resource_id=rid,
                kind=ResourceKind.SKILL,
                host_ids=readers,
                scope=scope,
                location=location,
                status=ChangeStatus.REMOVE,
                before=_display(TreeSpec(source=child, mode=InstallMode.COPY)),
                prior_hash=services.skills.observe(child).hash,
                operation=Operation.PLACE_TREE,
                hints=hints,
                notes=("owned by its marker",),
            )
            edits = (Edit(location=location, operation=Operation.REMOVE_TREE, hints=hints),)
            if current == marker.files:
                changes.append(replace(change, edits=edits))
            else:
                taken = rid in take_over
                changes.append(
                    replace(
                        change,
                        status=ChangeStatus.CONFLICT,
                        reason="changed outside SetMyVibe",
                        edits=edits if taken else (),
                    )
                )
    return changes


def _add_readers(entries: Sequence[_Entry], requests: dict[str, Target], order: Sequence[str]) -> None:
    """Add to each skill entry every host that reads its folder and asks for the same skill."""
    for entry in entries:
        folder = entry.target.location.path.parent
        for host_id, target in requests.items():
            if (
                host_id not in entry.host_ids
                and _reads_folder(target, folder)
                and _same_tree_request(entry.target.value, target.value)
            ):
                entry.host_ids.append(host_id)
        entry.host_ids.sort(key=order.index)


def _same_tree_request(a: object, b: object) -> bool:
    return isinstance(a, TreeSpec) and isinstance(b, TreeSpec) and (a.source, a.mode) == (b.source, b.mode)


def _merge_target(
    host: Host,
    ctx: HostContext,
    resource: Resource,
    rid: str,
    kind: ResourceKind,
    target: Target,
    resource_entries: list[_Entry],
    by_key: dict[str, _Entry],
    slots: dict[tuple[str, str], int],
    ordered: list[_Entry | Change],
) -> _Entry | None:
    if target.operation is Operation.PLACE_TREE:
        for entry in resource_entries:
            if (
                entry.target.operation is Operation.PLACE_TREE
                and _reads_folder(target, entry.target.location.path.parent)
                and _same_tree_request(entry.target.value, target.value)
            ):
                entry.host_ids.append(host.id)
                return None
    key = _merge_key(target)
    existing = by_key.get(key)
    if existing is not None:
        if _same_value(existing.target, target):
            existing.host_ids.append(host.id)
            return None
        first = existing.host_ids[0]
        ordered.append(
            _blocked(
                ctx.owner,
                rid,
                kind,
                host.id,
                ctx.scope,
                ctx.root,
                f"conflicts with {first} at {target.location.path}",
            )
        )
        return None
    slot_key = (rid, target.location.key())
    slot = slots.get(slot_key, 0)
    slots[slot_key] = slot + 1
    entry = _Entry(
        resource=resource,
        rid=rid,
        kind=kind,
        host_ids=[host.id],
        ctx=ctx,
        target=target,
        slot=slot,
        notes=list(target.notes),
    )
    by_key[key] = entry
    return entry


def _cli_edit(
    spec: CliSpec, op: Operation, location: Location, inverse: CliSpec, *, present: bool, value: JsonValue
) -> Edit:
    return Edit(
        location=location,
        operation=op,
        value=spec,
        hints={
            "inverse_argv": list(inverse.argv),
            "inverse_cwd": inverse.cwd.as_posix() if inverse.cwd else None,
            "expect_present": present,
            "expect_value": value,
        },
    )


def _spec(argv: Sequence[JsonValue] | JsonValue, cwd: JsonValue) -> CliSpec:
    items = cast(list[str], argv)
    return CliSpec(argv=tuple(items), cwd=Path(str(cwd)) if cwd else None)


def _tree_hints_from_observation(path: Path, store: Path | None, services: Services) -> dict[str, JsonValue]:
    state = services.skills.observe(path, store)
    if state.kind == "link" and state.target is not None:
        owned = store is not None and state.target == store
        return {
            "mode": "symlink",
            "target": state.target.as_posix(),
            "store": state.target.as_posix() if owned else "",
            "files": {},
        }
    if state.kind == "dir":
        return {
            "mode": "copy",
            "target": "",
            "store": "",
            "files": {k: v for k, v in services.files.tree_files(path, links=True).items()},
        }
    return {}


def _create_edits(entry: _Entry) -> list[Edit]:
    target = entry.target
    hints: dict[str, JsonValue] = {}
    if target.operation is Operation.BLOCK_SET:
        hints["position"] = target.position.value
    edits = list(target.pre_edits)
    if target.operation is Operation.CLI_SET and target.cli is not None:
        value = cast(JsonValue, target.value)
        delete = target.cli.delete_argv()
        edits.append(
            _cli_edit(target.cli.set_argv(value), Operation.CLI_SET, target.location, delete, present=True, value=value)
        )
    else:
        edits.append(Edit(location=target.location, operation=target.operation, value=target.value, hints=hints))
    return edits


def _update_edits(entry: _Entry, record: LedgerRecord | None, observed: Observed, services: Services) -> list[Edit]:
    target = entry.target
    loc = target.location
    op = target.operation
    if op is Operation.PLACE_TREE:
        return [
            Edit(
                location=loc,
                operation=Operation.REMOVE_TREE,
                hints=_tree_hints_from_observation(
                    loc.path,
                    record_store(record.hints) if record is not None else cast(TreeSpec, target.value).store,
                    services,
                ),
            ),
            Edit(location=loc, operation=Operation.PLACE_TREE, value=target.value),
        ]
    if op is Operation.CLI_SET and target.cli is not None:
        value = cast(JsonValue, target.value)
        old_value = observed.value if observed.present else None
        old_set = target.cli.set_argv(cast(JsonValue, old_value))
        delete = target.cli.delete_argv()
        return [
            *target.pre_edits,
            _cli_edit(delete, Operation.CLI_DELETE, loc, old_set, present=False, value=None),
            _cli_edit(target.cli.set_argv(value), Operation.CLI_SET, loc, delete, present=True, value=value),
        ]
    if op is Operation.LIST_ADD:
        old = record.hints.get("item") if record else None
        edits = list(target.pre_edits)
        if record is not None:
            edits.append(Edit(location=loc, operation=Operation.LIST_REMOVE, value=old))
        edits.append(Edit(location=loc, operation=Operation.LIST_ADD, value=target.value))
        return edits
    hints: dict[str, JsonValue] = {}
    if op is Operation.BLOCK_SET:
        hints["position"] = target.position.value
    return [*target.pre_edits, Edit(location=loc, operation=op, value=target.value, hints=hints)]


def _file_hints(record: LedgerRecord, ledger: Ledger) -> dict[str, JsonValue]:
    """Merge the creation hints of every record in the same file (pruning only removes empty containers)."""
    hints = dict(record.hints)
    created: list[list[str | int]] = []
    created_file = False
    for other in ledger.records:
        if other.strategy != "file" or other.path != record.path:
            continue
        created_file = created_file or other.hints.get("created_file") is True
        for item in cast(list[list[str | int]], other.hints.get("created") or []):
            if item not in created:
                created.append(item)
    created.sort(key=len)
    hints["created"] = cast(JsonValue, created)
    hints["created_file"] = created_file
    return hints


def _remove_edits(record: LedgerRecord, ledger: Ledger, services: Services) -> list[Edit]:
    loc = record.location()
    op = Operation(record.operation)
    hints = _file_hints(record, ledger) if record.strategy == "file" else dict(record.hints)
    if op is Operation.SET:
        return [Edit(location=loc, operation=Operation.DELETE, hints=hints)]
    if op is Operation.LIST_ADD:
        return [Edit(location=loc, operation=Operation.LIST_REMOVE, value=hints.get("item"), hints=hints)]
    if op is Operation.BLOCK_SET:
        return [Edit(location=loc, operation=Operation.BLOCK_DELETE, hints=hints)]
    if op is Operation.WRITE_FILE:
        return [Edit(location=loc, operation=Operation.DELETE_FILE, hints=hints)]
    if op is Operation.PLACE_TREE:
        return [
            Edit(
                location=loc,
                operation=Operation.REMOVE_TREE,
                hints=_tree_hints_from_observation(loc.path, record_store(record.hints), services),
            )
        ]
    old_set = _spec(cast(list[JsonValue], hints.get("set_argv", [])), hints.get("set_cwd"))
    delete = _spec(cast(list[JsonValue], hints.get("delete_argv", [])), hints.get("delete_cwd"))
    return [_cli_edit(delete, Operation.CLI_DELETE, loc, old_set, present=False, value=None)]


def _decide(
    entry: _Entry,
    owner: str,
    scope: Scope,
    ledger: Ledger,
    take_over: Collection[str],
    services: Services,
) -> Change:
    target = entry.target
    loc = target.location
    op = target.operation
    desired_hash = desired_hash_of(op, target.value, services)
    observed = observe_location(loc, op, target.value, services=services)
    static = _static_hints(target, services)
    static["slot"] = entry.slot
    change = Change(
        owner=owner,
        resource_id=entry.rid,
        kind=entry.kind,
        host_ids=tuple(entry.host_ids),
        scope=scope,
        location=loc,
        status=ChangeStatus.KEEP,
        before=_display(observed.value) if observed.present else None,
        after=_display(target.value),
        prior_hash=observed.hash,
        prior_file_hash=observed.file_hash,
        desired_hash=desired_hash,
        notes=tuple(entry.notes),
        shell_command=target.shell_command,
        operation=op,
        slot=entry.slot,
        hints=static,
    )
    if observed.error is not None:
        return replace(change, status=ChangeStatus.BLOCKED, reason=observed.error)
    own = next((r for r in ledger.records if r.record_key() == change.record_key()), None)
    here = _records_at(ledger, loc)
    if own is None:
        # A link that the user added later gives the folder another path; the record of the old path still counts.
        same = (r for r in here if (r.owner, r.resource_id, r.scope) == (owner, entry.rid, scope.key()))
        own = next(same, None) if op is Operation.PLACE_TREE else None
    others = [r for r in here if r.owner != owner]
    taken = entry.rid in take_over
    if observed.present and observed.hash == desired_hash:
        recorded = own is not None and own.record_key() == change.record_key()
        # A folder that changed together with its source needs a record of its new content.
        stale = op is Operation.PLACE_TREE and own is not None and own.content_hash != desired_hash
        return replace(change, status=ChangeStatus.KEEP if recorded and not stale else ChangeStatus.ADOPT)
    if op is Operation.LIST_ADD:
        if own is not None and own.hints.get("item") is not None:
            old = observe_location(loc, op, own.hints.get("item"), services=services)
            if old.present:
                return replace(
                    change, status=ChangeStatus.UPDATE, edits=tuple(_update_edits(entry, own, observed, services))
                )
        return replace(change, status=ChangeStatus.CREATE, edits=tuple(_create_edits(entry)))
    if not observed.present:
        return replace(change, status=ChangeStatus.CREATE, edits=tuple(_create_edits(entry)))
    other_owner = next((r for r in others if r.content_hash != desired_hash), None)
    if other_owner is not None:
        return _conflict(change, entry, own, observed, taken, f"owned by {other_owner.owner}", services)
    if op is Operation.PLACE_TREE and observed.value == {"link": cast(TreeSpec, target.value).source.as_posix()}:
        return replace(change, status=ChangeStatus.UPDATE, edits=tuple(_update_edits(entry, own, observed, services)))
    if own is not None and own.content_hash == _observe_own(own, observed, services).hash:
        return replace(change, status=ChangeStatus.UPDATE, edits=tuple(_update_edits(entry, own, observed, services)))
    reason = "changed outside SetMyVibe" if own is not None else "an entry with this name already exists"
    return _conflict(change, entry, own, observed, taken, reason, services)


def _observe_own(own: LedgerRecord, observed: Observed, services: Services) -> Observed:
    """The location as the owner's record placed it: a skill link hashes with the store of the record."""
    if Operation(own.operation) is not Operation.PLACE_TREE:
        return observed
    return observe_location(own.location(), Operation.PLACE_TREE, services=services, store=record_store(own.hints))


def _conflict(
    change: Change,
    entry: _Entry,
    own: LedgerRecord | None,
    observed: Observed,
    taken: bool,
    reason: str,
    services: Services,
) -> Change:
    edits = tuple(_update_edits(entry, own, observed, services)) if taken else ()
    return replace(change, status=ChangeStatus.CONFLICT, reason=reason, edits=edits)


def _remove_change(
    record: LedgerRecord,
    scope: Scope,
    ledger: Ledger,
    leaving: Collection[RecordKey],
    take_over: Collection[str],
    services: Services,
) -> Change:
    """The removal of a record. leaving holds the keys of every record that this plan removes."""
    loc = record.location()
    op = Operation(record.operation)
    source = record.hints.get("source")
    linked = isinstance(source, str) and source != "" and _is_source(loc, Path(source), record_store(record.hints))
    if op is Operation.PLACE_TREE and linked:
        return Change(
            owner=record.owner,
            resource_id=record.resource_id,
            kind=ResourceKind(record.kind),
            host_ids=record.host_ids,
            scope=scope,
            location=loc,
            status=ChangeStatus.REMOVE,
            operation=op,
            slot=record.slot,
            hints=dict(record.hints),
            notes=(f"{SOURCE_NOTE}: only the record is dropped",),
        )
    observed = observe_location(loc, op, record.hints.get("item"), services=services, store=record_store(record.hints))
    change = Change(
        owner=record.owner,
        resource_id=record.resource_id,
        kind=ResourceKind(record.kind),
        host_ids=record.host_ids,
        scope=scope,
        location=loc,
        status=ChangeStatus.REMOVE,
        before=_display(observed.value) if observed.present else None,
        prior_hash=observed.hash,
        prior_file_hash=observed.file_hash,
        operation=op,
        slot=record.slot,
        hints=dict(record.hints),
    )
    if observed.error is not None:
        return replace(change, status=ChangeStatus.BLOCKED, reason=observed.error)
    # A skill folder stays while a record names it: of another owner, also with older content, or of the same owner in
    # another project or for another agent.
    tree = op is Operation.PLACE_TREE
    shared = [
        r
        for r in _records_at(ledger, loc)
        if (r.owner != record.owner and (tree or r.content_hash == record.content_hash))
        or (r.owner == record.owner and tree and r.record_key() not in leaving)
    ]
    if shared:
        return replace(change, notes=(f"still recorded by {shared[0].owner}: only the record is dropped",))
    if not observed.present:
        return replace(change, notes=("already absent",))
    edits = tuple(_remove_edits(record, ledger, services))
    if observed.hash == record.content_hash:
        return replace(change, edits=edits)
    taken = record.resource_id in take_over
    return replace(
        change, status=ChangeStatus.CONFLICT, reason="changed outside SetMyVibe", edits=edits if taken else ()
    )


def _legacy_changes(vibe: Vibe, selected: Sequence[Host], scope: Scope, env: Env, services: Services) -> list[Change]:
    changes: list[Change] = []
    by_id = {h.id: h for h in selected}
    for entry in vibe.legacy:
        host = by_id.get(entry.host)
        if host is None or entry.scope is not scope.kind:
            continue
        ctx = HostContext(
            host=host, env=env, scope=scope, owner=vibe.owner, root=host.root(env), probe=services.processes
        )
        listed = host.files(ctx).get(entry.file)
        if listed is None:
            continue
        try:
            path = services.files.write_destination(listed)
        except InvalidInputError:
            continue
        data = services.files.read_bytes(path)
        if data is None:
            continue
        try:
            document = codec_for(path)(data)
            if isinstance(document, MarkdownDocument):
                continue
            value = document.get(entry.selector)
        except CodecError:
            continue
        if isinstance(value, Missing):
            continue
        loc = Location(strategy=Strategy.FILE, path=path, selector=entry.selector)
        sel_text = "/".join(str(s) for s in entry.selector)
        rid = f"legacy:{host.id}:{entry.file}:{sel_text}"

        def make(
            item: JsonValue,
            op: Operation,
            loc: Location = loc,
            rid: str = rid,
            host_id: str = host.id,
            data: bytes = data,
        ) -> Change:
            return Change(
                owner=vibe.owner,
                resource_id=rid,
                kind=ResourceKind.RAW_SETTING,
                host_ids=(host_id,),
                scope=scope,
                location=loc,
                status=ChangeStatus.REMOVE,
                before=item,
                prior_hash=content_hash(item),
                prior_file_hash=content_hash(data),
                edits=(Edit(location=loc, operation=op, value=item),),
                notes=("legacy entry",),
                legacy=True,
            )

        if isinstance(value, list):
            changes.extend(make(item, Operation.LIST_REMOVE) for item in value if entry.matches(item))
        elif entry.matches(value):
            changes.append(make(value, Operation.DELETE))
    return changes


def _next_steps(
    changes: Sequence[Change],
    selected: Sequence[Host],
    scope: Scope,
    owner: str,
    env: Env,
    services: Services,
    take_over: Collection[str],
) -> tuple[str, ...]:
    writing = {
        host_id
        for c in changes
        if c.edits and (c.status is not ChangeStatus.CONFLICT or c.resource_id in take_over)
        for host_id in c.host_ids
    }
    steps: list[str] = []
    for host in selected:
        if host.id not in writing:
            continue
        ctx = HostContext(host=host, env=env, scope=scope, owner=owner, root=host.root(env), probe=services.processes)
        for step in host.next_steps(ctx):
            if step not in steps:
                steps.append(step)
    return tuple(steps)


_FILE_LIMIT = 20
_SCRIPT_SUFFIXES = (".py", ".sh", ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl", ".ps1", ".bat", ".cmd")


def _list_skill_files(change: Change, target: Target, services: Services) -> Change:
    """Name the files that a skill installs, those that an agent can run first."""
    writes = change.status in (ChangeStatus.CREATE, ChangeStatus.UPDATE, ChangeStatus.CONFLICT)
    if target.operation is not Operation.PLACE_TREE or not writes:
        return change
    spec = cast(TreeSpec, target.value)
    names = sorted(
        (name for name in services.files.tree_files(spec.source, spec.overrides) if name != MARKER_NAME),
        key=lambda name: (not (name.startswith("scripts/") or name.endswith(_SCRIPT_SUFFIXES)), name),
    )
    listed = ", ".join(names[:_FILE_LIMIT])
    if len(names) > _FILE_LIMIT:
        listed += f" and {len(names) - _FILE_LIMIT} more"
    return replace(change, notes=(*change.notes, f"files: {listed}"))


def _note_linked_folder(change: Change, scope: Scope) -> Change:
    """Say where a project change goes when a linked folder takes it outside the project.

    A linked file is followed before, so its change already names the real file.
    """
    project, path = scope.project, change.location.path
    if project is None or not path.is_relative_to(project):
        return change
    if not change.edits and change.status is not ChangeStatus.CONFLICT:
        return change
    real = path.parent.resolve(strict=False) / path.name
    if real.is_relative_to(project.resolve(strict=False)):
        return change
    links = [folder for folder in reversed(path.parents) if folder.is_relative_to(project) and folder.is_symlink()]
    if not links:
        return change
    return replace(change, notes=(*change.notes, f"writes through the link {links[0]} to {real}"))


def _tree_places(changes: Sequence[Change]) -> set[Path]:
    return {_real_place(c.location.path) for c in changes if c.location.strategy is Strategy.TREE}


def _one_removal_per_place(removals: Sequence[Change], kept: Sequence[Change]) -> list[Change]:
    """Remove a skill folder once when linked folders give it more than one record; the other records are dropped.

    A place that the plan still installs keeps its files: only the old record goes.
    """
    used = _tree_places(kept)
    # The record that matches the files does the removal, so it comes before one that is in conflict.
    order = sorted(range(len(removals)), key=lambda i: removals[i].status is ChangeStatus.CONFLICT)
    result = list(removals)
    for index in order:
        change = removals[index]
        if change.location.strategy is not Strategy.TREE:
            continue
        place = _real_place(change.location.path)
        if place in used:
            note = "the same folder through a link: only the record is dropped"
            result[index] = replace(change, status=ChangeStatus.REMOVE, reason=None, edits=(), notes=(note,))
        used.add(place)
    return result


def _plan_common(
    owner: str,
    resources: Sequence[Resource],
    *,
    hosts: Sequence[Host],
    selection: HostSelection,
    scope: Scope,
    env: Env,
    services: Services,
) -> tuple[Sequence[Host], list[_Entry | Change]]:
    detections = {d.host_id: d for d in detect_hosts(hosts, env, services.processes, versions=False)}
    selected = resolve_selection(selection, hosts, detections)
    configurable = frozenset(host_id for host_id, detection in detections.items() if detection.configurable)
    return selected, _collect(owner, resources, selected, hosts, scope, env, services, configurable)


def build_plan(
    vibe: Vibe,
    *,
    hosts: Sequence[Host],
    selection: HostSelection,
    scope: Scope,
    take_over: Collection[str],
    ledger: Ledger,
    env: Env,
    services: Services,
) -> Plan:
    selected, ordered = _plan_common(
        vibe.owner, vibe.resources, hosts=hosts, selection=selection, scope=scope, env=env, services=services
    )
    changes: list[Change] = []
    produced: set[tuple[str, str, str]] = set()
    blocked: set[tuple[str, str]] = set()
    for item in ordered:
        if isinstance(item, Change):
            changes.append(item)
            if item.status is ChangeStatus.BLOCKED:
                blocked.update((item.resource_id, host_id) for host_id in item.host_ids)
            continue
        change = _source_change(item, vibe.owner, scope) or _decide(
            item, vibe.owner, scope, ledger, take_over, services
        )
        changes.append(_list_skill_files(change, item.target, services))
        produced.add(change.record_key())
    selected_ids = {h.id for h in selected}
    leaving: list[LedgerRecord] = []
    for record in ledger.for_owner(vibe.owner, scope.key()):
        if record.record_key() in produced or not selected_ids.intersection(record.host_ids):
            continue
        if any((record.resource_id, host_id) in blocked for host_id in record.host_ids):
            # The vibe still wants this resource; a blocked target keeps its record and its entry.
            continue
        leaving.append(record)
    leaving_keys = {record.record_key() for record in leaving}
    # A record that this plan writes again is handled by _one_removal_per_place.
    removals = [_remove_change(r, scope, ledger, leaving_keys | produced, take_over, services) for r in leaving]
    changes.extend(_one_removal_per_place(removals, changes))
    planned_locations = _tree_places(changes)
    changes.extend(_marker_removals(vibe, selected, hosts, scope, ledger, planned_locations, take_over, env, services))
    changes.extend(_legacy_changes(vibe, selected, scope, env, services))
    changes = [_note_linked_folder(change, scope) for change in changes]
    next_steps = _next_steps(changes, selected, scope, vibe.owner, env, services, take_over)
    return Plan(
        owner=vibe.owner,
        vibe=vibe,
        scope=scope,
        host_ids=tuple(h.id for h in selected),
        changes=tuple(changes),
        next_steps=next_steps,
        take_over=frozenset(take_over),
    )


def build_remove_plan(
    owner: str,
    *,
    hosts: Sequence[Host],
    selection: HostSelection,
    scope: Scope,
    take_over: Collection[str],
    ledger: Ledger,
    env: Env,
    services: Services,
) -> Plan:
    if not owner:
        raise InvalidInputError("remove needs an owner")
    plan = build_plan(
        Vibe(owner=owner, resources=()),
        hosts=hosts,
        selection=selection,
        scope=scope,
        take_over=take_over,
        ledger=ledger,
        env=env,
        services=services,
    )
    return Plan(
        owner=plan.owner,
        vibe=None,
        scope=plan.scope,
        host_ids=plan.host_ids,
        changes=plan.changes,
        next_steps=plan.next_steps,
        take_over=plan.take_over,
    )
