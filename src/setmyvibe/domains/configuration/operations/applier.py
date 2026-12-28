from __future__ import annotations

from collections.abc import Callable, Sequence
from contextlib import ExitStack
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from setmyvibe._version import __version__
from setmyvibe.contracts import (
    ApplyError,
    CliSpec,
    ConflictError,
    Edit,
    Env,
    JsonValue,
    Operation,
    PlanStaleError,
    RollbackError,
    Services,
    SetmyvibeError,
    Strategy,
    TreeSpec,
    holds_secrets,
    record_store,
    tree_spec_from_json,
    tree_spec_to_json,
)
from setmyvibe.domains.configuration.contracts import ApplyResult, Change, ChangeStatus, Plan
from setmyvibe.domains.configuration.engine.file_render import render_edits
from setmyvibe.domains.configuration.engine.skill_tree import desired_state_hash
from setmyvibe.domains.configuration.operations.backups import prune_backups, store_backup, store_tree_backup
from setmyvibe.domains.configuration.operations.checkpoints import checkpoint
from setmyvibe.domains.configuration.operations.journal import (
    CliMutation,
    FileMutation,
    Journal,
    JournalState,
    Mutation,
    TreeMutation,
    append_progress,
    delete_journal,
    new_operation_id,
    read_progress,
    set_state,
    stage_path,
    write_journal,
)
from setmyvibe.domains.configuration.operations.ledger import Ledger, LedgerRecord, VibeRegistration, ledger_lock
from setmyvibe.domains.configuration.operations.observe import observe_location
from setmyvibe.domains.configuration.operations.oplog import OperationLog
from setmyvibe.domains.configuration.operations.rollback import RollbackConflict, cli_state, rollback_mutations
from setmyvibe.domains.configuration.operations.state import StatePaths, lock_timeout
from setmyvibe.shared.engine.hashing import canonical_json, content_hash
from setmyvibe.shared.engine.hosts.base import Host

CREATE_OPS = {
    Operation.SET,
    Operation.LIST_ADD,
    Operation.BLOCK_SET,
    Operation.WRITE_FILE,
    Operation.PLACE_TREE,
    Operation.CLI_SET,
}


def _is_file_edit(edit: Edit) -> bool:
    return edit.location.strategy is Strategy.FILE


def _active(plan: Plan) -> list[tuple[int, Change]]:
    return [
        (i, c)
        for i, c in enumerate(plan.changes)
        if c.edits and (c.status is not ChangeStatus.CONFLICT or c.resource_id in plan.take_over)
    ]


def _is_removal(change: Change) -> bool:
    return change.status in (ChangeStatus.REMOVE, ChangeStatus.CONFLICT) and not any(
        e.operation in CREATE_OPS for e in change.edits
    )


def _verify_fresh(active: Sequence[tuple[int, Change]], services: Services) -> None:
    for _, change in active:
        loc = change.location
        if loc.strategy is Strategy.FILE or change.legacy:
            current = services.files.read_bytes(loc.path)
            now = content_hash(current) if current is not None else None
            if now != change.prior_file_hash:
                raise PlanStaleError("The plan is stale. Run plan again.")
            continue
        op = change.operation or Operation.SET
        observed = observe_location(
            loc, op, change.hints.get("item"), services=services, store=record_store(change.hints)
        )
        if observed.hash != change.prior_hash:
            raise PlanStaleError("The plan is stale. Run plan again.")


def _build_mutations(
    plan: Plan, active: Sequence[tuple[int, Change]], paths: StatePaths, op_id: str, services: Services
) -> tuple[list[Mutation], dict[int, dict[str, JsonValue]], dict[int, bytes]]:
    groups: dict[Path, list[tuple[int, int, Edit]]] = {}
    for ci, change in active:
        for ei, edit in enumerate(change.edits):
            if _is_file_edit(edit):
                groups.setdefault(edit.location.path, []).append((ci, ei, edit))
    mutations: list[Mutation] = []
    dynamic: dict[int, dict[str, JsonValue]] = {}
    staged: dict[int, bytes] = {}
    emitted: set[Path] = set()
    for _ci, change in active:
        for edit in change.edits:
            index = len(mutations)
            if _is_file_edit(edit):
                path = edit.location.path
                if path in emitted:
                    continue
                emitted.add(path)
                group = groups[path]
                prior = services.files.read_bytes(path)
                render = render_edits(path, prior, [g[2] for g in group])
                for (gci, _gei, gedit), hint in zip(group, render.hints, strict=True):
                    if gedit.operation in CREATE_OPS:
                        dynamic[gci] = hint
                    elif gci not in dynamic:
                        dynamic[gci] = {}
                if render.new == prior:
                    continue
                mutations.append(
                    FileMutation(
                        index=index,
                        destination=path,
                        expected_prior_hash=content_hash(prior) if prior is not None else None,
                        desired_hash=content_hash(render.new) if render.new is not None else None,
                        stage_path=stage_path(paths, op_id, index) if render.new is not None else None,
                        backup_path=None,
                        mode=services.files.file_mode(path),
                    )
                )
                if render.new is not None:
                    staged[index] = render.new
            elif edit.location.strategy is Strategy.TREE:
                dest = edit.location.path
                if edit.operation is Operation.PLACE_TREE:
                    spec = cast(TreeSpec, edit.value)
                    mutations.append(
                        TreeMutation(
                            index=index,
                            operation="place",
                            destination=dest,
                            spec=tree_spec_to_json(spec),
                            expected_prior_state=None,
                            desired_state=desired_state_hash(spec, services.files.tree_hash),
                            hints={
                                k: v
                                for k, v in change.hints.items()
                                if k in ("mode", "target", "source", "store", "files")
                            },
                        )
                    )
                else:
                    state = services.skills.observe(dest, record_store(edit.hints))
                    mutations.append(
                        TreeMutation(
                            index=index,
                            operation="remove",
                            destination=dest,
                            spec=None,
                            expected_prior_state=state.hash,
                            desired_state=None,
                            hints=dict(edit.hints),
                        )
                    )
            else:
                spec_cli = cast(CliSpec, edit.value)
                present = bool(edit.hints.get("expect_present"))
                mutations.append(
                    CliMutation(
                        index=index,
                        argv=spec_cli.argv,
                        cwd=spec_cli.cwd,
                        inverse_argv=tuple(cast(list[str], edit.hints.get("inverse_argv", []))),
                        inverse_cwd=Path(str(edit.hints["inverse_cwd"])) if edit.hints.get("inverse_cwd") else None,
                        observe_path=edit.location.path,
                        observe_selector=edit.location.selector,
                        expected_present=present,
                        expected_after=edit.hints.get("expect_value") if present else None,
                        observe_file_created=not edit.location.path.exists(),
                    )
                )
    return mutations, dynamic, staged


def _transfer_creation_hints(before: Ledger, after: Ledger, dropped: Sequence[tuple[str, str, str]]) -> Ledger:
    """Keep the creation hints of a dropped record on a surviving record of the same file."""
    gone = set(dropped)
    heirs: dict[tuple[str, str, str], LedgerRecord] = {}
    for record in before.records:
        if record.record_key() not in gone or record.strategy != "file":
            continue
        created = cast(list[list[str | int]], record.hints.get("created") or [])
        created_file = record.hints.get("created_file") is True
        if not created and not created_file:
            continue
        heir = next(
            (heirs.get(r.record_key(), r) for r in after.records if r.strategy == "file" and r.path == record.path),
            None,
        )
        if heir is None:
            continue
        merged = [*cast(list[list[str | int]], heir.hints.get("created") or [])]
        merged.extend(item for item in created if item not in merged)
        merged.sort(key=len)
        hints = {**heir.hints, "created": cast(JsonValue, merged)}
        hints["created_file"] = heir.hints.get("created_file") is True or created_file
        heirs[heir.record_key()] = replace(heir, hints=hints)
    return after.with_changes(add=heirs.values()) if heirs else after


def _ledger_after(plan: Plan, ledger: Ledger, dynamic: dict[int, dict[str, JsonValue]], now: str) -> Ledger:
    add: list[LedgerRecord] = []
    drop: list[tuple[str, str, str]] = []
    digest = plan.vibe.digest() if plan.vibe is not None else ""
    for ci, change in enumerate(plan.changes):
        if change.legacy:
            continue
        taken = change.resource_id in plan.take_over
        existing = next((r for r in ledger.records if r.record_key() == change.record_key()), None)
        if change.unowned:
            if existing is not None:
                drop.append(existing.record_key())
            continue
        if change.status is ChangeStatus.KEEP:
            if existing is not None and (existing.vibe_digest != digest or existing.host_ids != change.host_ids):
                add.append(replace(existing, vibe_digest=digest, host_ids=change.host_ids))
            continue
        if change.status is ChangeStatus.BLOCKED:
            continue
        if change.status is ChangeStatus.CONFLICT and not taken:
            continue
        if _is_removal(change):
            drop.append(change.record_key())
            continue
        assert change.operation is not None and change.desired_hash is not None
        hints: dict[str, JsonValue] = dict(change.hints)
        dyn = dynamic.get(ci, {})
        if change.status is ChangeStatus.ADOPT:
            hints.update({"created": [], "created_file": False})
        else:
            hints.update({k: v for k, v in dyn.items() if k in ("created", "created_file", "separator")})
            if change.status in (ChangeStatus.UPDATE, ChangeStatus.CONFLICT) and existing is not None:
                for key in ("created", "created_file", "separator"):
                    if key in existing.hints:
                        hints[key] = existing.hints[key]
        add.append(
            LedgerRecord(
                owner=change.owner,
                resource_id=change.resource_id,
                kind=change.kind.value,
                host_ids=change.host_ids,
                scope=change.scope.key(),
                strategy=change.location.strategy.value,
                path=change.location.path,
                selector=change.location.selector,
                operation=change.operation.value,
                content_hash=change.desired_hash,
                hints=hints,
                vibe_digest=digest,
                version=__version__,
                applied_at=now,
            )
        )
    vibes: dict[str, VibeRegistration | None] = {}
    if plan.vibe is not None:
        previous = ledger.vibes.get(plan.owner)
        host_ids = tuple(sorted({*(previous.host_ids if previous else ()), *plan.host_ids}))
        vibe_json = plan.vibe.to_json()
        if (
            previous is None
            or previous.digest != digest
            or previous.host_ids != host_ids
            or previous.scope != plan.scope.key()
        ):
            vibes[plan.owner] = VibeRegistration(
                digest=digest, vibe=vibe_json, host_ids=host_ids, scope=plan.scope.key(), applied_at=now
            )
    after = _transfer_creation_hints(ledger, ledger.with_changes(add=add, drop=drop), drop)
    if plan.vibe is None and not after.for_owner(plan.owner):
        vibes[plan.owner] = None
    return after.with_changes(vibes=vibes)


def _commit(m: Mutation, services: Services) -> None:
    if isinstance(m, FileMutation):
        if m.desired_hash is None:
            services.files.delete_file(m.destination)
            return
        assert m.stage_path is not None
        data = m.stage_path.read_bytes()
        services.files.atomic_write(m.destination, data, secret=holds_secrets(m.destination))
    elif isinstance(m, TreeMutation):
        if m.operation == "place":
            assert m.spec is not None
            services.skills.place(m.destination, tree_spec_from_json(m.spec))
        else:
            services.skills.remove(m.destination, m.hints)
    else:
        services.processes.run_cli(CliSpec(argv=m.argv, cwd=m.cwd))


def _final_mutations(mutations: Sequence[Mutation]) -> list[Mutation]:
    """Keep the last mutation per target: only the final state of a target is verified."""
    last: dict[tuple[object, ...], Mutation] = {}
    for m in mutations:
        if isinstance(m, FileMutation):
            key: tuple[object, ...] = ("file", m.destination)
        elif isinstance(m, TreeMutation):
            key = ("tree", m.destination)
        else:
            key = ("cli", m.observe_path, m.observe_selector)
        last[key] = m
    return list(last.values())


def _verify(m: Mutation, services: Services) -> None:
    if isinstance(m, FileMutation):
        data = services.files.read_bytes(m.destination)
        actual = content_hash(data) if data is not None else None
        if actual != m.desired_hash:
            raise ApplyError(f"Verification failed: {m.destination} does not hold the expected content")
    elif isinstance(m, TreeMutation):
        state = services.skills.observe(m.destination, record_store(m.hints))
        if m.operation == "place":
            if state.hash != m.desired_state:
                raise ApplyError(f"Verification failed: {m.destination} does not hold the expected skill")
        elif state.kind != "absent":
            raise ApplyError(f"Verification failed: {m.destination} still exists")
    else:
        present, value = cli_state(m, services)
        if present != m.expected_present or (present and canonical_json(value) != canonical_json(m.expected_after)):
            raise ApplyError(f"Verification failed: {m.observe_path} does not hold the expected registration")


def _stage(
    paths: StatePaths, op_id: str, mutations: Sequence[Mutation], staged: dict[int, bytes], services: Services
) -> list[Mutation]:
    result: list[Mutation] = []
    for m in mutations:
        if isinstance(m, FileMutation):
            backup: Path | None = None
            prior = services.files.read_bytes(m.destination)
            if prior is not None:
                backup = store_backup(paths, op_id, m.index, prior, services)
            if m.index in staged:
                assert m.stage_path is not None
                services.files.atomic_write(m.stage_path, staged[m.index], secret=True)
            result.append(replace(m, backup_path=backup))
        elif isinstance(m, TreeMutation) and m.operation == "remove":
            tree_backup: Path | None = None
            store = record_store(m.hints)
            if m.destination.is_dir() and not m.destination.is_symlink():
                tree_backup = store_tree_backup(paths, op_id, m.index, m.destination, services)
            elif store is not None and services.files.link_target(m.destination) == store and store.is_dir():
                tree_backup = store_tree_backup(paths, op_id, m.index, store, services)
            result.append(replace(m, backup_path=tree_backup))
        else:
            result.append(m)
    return result


def apply_plan(
    plan: Plan,
    *,
    hosts: Sequence[Host],
    env: Env,
    services: Services,
    recover: Callable[[], object],
) -> ApplyResult:
    untaken = [c for c in plan.conflicts if c.resource_id not in plan.take_over]
    if untaken:
        names = ", ".join(c.resource_id for c in untaken)
        raise ConflictError(f"Conflicts need --take-over or a manual fix: {names}")
    recover()
    paths = StatePaths(env)
    paths.ensure(services)
    op_id = new_operation_id()
    log = OperationLog(paths, op_id, services)
    active = _active(plan)
    by_id = {h.id: h for h in hosts}
    roots = sorted(
        {by_id[h].root(env) for _, c in active for h in c.host_ids if h in by_id}, key=lambda p: p.as_posix()
    )
    timeout = lock_timeout(env)
    with ExitStack() as stack:
        stack.enter_context(ledger_lock(paths, env, services))
        for root in roots:
            stack.enter_context(services.files.lock(paths.host_lock_path(root), timeout=timeout))
        ledger = Ledger.load(paths)
        _verify_fresh(active, services)
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        mutations, dynamic, staged = _build_mutations(plan, active, paths, op_id, services)
        after = _ledger_after(plan, ledger, dynamic, now)
        if not mutations and after.to_json() == ledger.to_json():
            log.info(f"apply {plan.owner}: nothing to change")
            return ApplyResult(op_id, plan.changes, plan.next_steps, log.path)
        journal = Journal(
            operation_id=op_id,
            created_at=now,
            state=JournalState.PREPARED,
            mutations=tuple(mutations),
            ledger_after=after.to_json(),
            host_roots=tuple(roots),
            scope=plan.scope.key(),
        )
        write_journal(paths, journal, services)
        checkpoint("journal-written", env)
        journal = replace(journal, mutations=tuple(_stage(paths, op_id, mutations, staged, services)))
        write_journal(paths, journal, services)
        checkpoint("staged", env)
        set_state(paths, op_id, JournalState.COMMITTING, services)
        try:
            for m in journal.mutations:
                checkpoint(f"commit-{m.index}-before", env)
                _commit(m, services)
                append_progress(paths, op_id, m.index)
                checkpoint(f"commit-{m.index}-after", env)
            for m in _final_mutations(journal.mutations):
                _verify(m, services)
        except Exception as exc:
            _rollback(paths, journal, op_id, services, log)
            if isinstance(exc, SetmyvibeError):
                raise
            raise ApplyError(f"Apply failed and was rolled back: {exc}") from exc
        set_state(paths, op_id, JournalState.VERIFIED, services)
        checkpoint("verified", env)
        after.save(paths, services)
        checkpoint("ledger-written", env)
        delete_journal(paths, op_id)
        prune_backups(paths, keep=10)
    log.info(f"apply {plan.owner}: {len(mutations)} mutation(s) applied")
    return ApplyResult(op_id, plan.changes, plan.next_steps, log.path)


def _rollback(paths: StatePaths, journal: Journal, op_id: str, services: Services, log: OperationLog) -> None:
    committed = read_progress(paths, op_id)
    try:
        rollback_mutations(journal, committed, services)
    except (RollbackConflict, SetmyvibeError, OSError) as exc:
        log.error(f"rollback failed: {exc}")
        raise RollbackError(
            f"Rollback failed: {exc}. The journal stays at {paths.journal / op_id}. Run 'setmyvibe recover'."
        ) from exc
    delete_journal(paths, op_id)
    log.error("apply failed; every change was rolled back")
