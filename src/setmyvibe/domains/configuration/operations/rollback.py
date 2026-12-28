from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

from setmyvibe.contracts import (
    CliSpec,
    CodecError,
    JsonValue,
    Services,
    SetmyvibeError,
    holds_secrets,
    record_store,
)
from setmyvibe.domains.configuration.operations.journal import CliMutation, FileMutation, Journal, TreeMutation
from setmyvibe.shared.engine.codecs.jsonc import JsonDocument
from setmyvibe.shared.engine.hashing import Missing, canonical_json, content_hash


class RollbackConflict(Exception):
    pass


def _undo_file(m: FileMutation, services: Services) -> None:
    data = services.files.read_bytes(m.destination)
    current = content_hash(data) if data is not None else None
    if current == m.expected_prior_hash:
        return
    if current != m.desired_hash:
        raise RollbackConflict(f"{m.destination} changed since the operation started")
    if m.backup_path is not None:
        prior = services.files.read_bytes(m.backup_path)
        if prior is None:
            raise RollbackConflict(f"the backup {m.backup_path} is missing")
        services.files.atomic_write(m.destination, prior, secret=holds_secrets(m.destination))
    else:
        services.files.delete_file(m.destination)


def _undo_tree(m: TreeMutation, services: Services) -> None:
    store = record_store(m.hints)
    state = services.skills.observe(m.destination, store)
    if m.operation == "place":
        if state.kind == "absent":
            # A place can stop between its store write and its link: the store entry has no link yet.
            if store is not None and store.exists():
                services.skills.remove_store(store)
            return
        if state.hash != m.desired_state:
            raise RollbackConflict(f"{m.destination} changed since the operation started")
        services.skills.remove(m.destination, m.hints)
        return
    if state.kind == "absent":
        services.skills.restore(m.destination, m.backup_path, m.hints)
        return
    if state.hash != m.expected_prior_state:
        raise RollbackConflict(f"{m.destination} changed since the operation started")


def cli_state(m: CliMutation, services: Services) -> tuple[bool, JsonValue]:
    data = services.files.read_bytes(m.observe_path)
    if data is None:
        return False, None
    try:
        value = JsonDocument.parse(data).get(m.observe_selector)
    except CodecError as exc:
        raise RollbackConflict(f"{m.observe_path} does not parse: {exc}") from exc
    if isinstance(value, Missing):
        return False, None
    return True, value


def _undo_cli(m: CliMutation, services: Services, *, committed: bool) -> None:
    present, value = cli_state(m, services)
    if present != m.expected_present:
        return
    if present and canonical_json(value) != canonical_json(m.expected_after):
        if not committed:
            # The command after the last committed one may not have run: the entry is not ours.
            return
        selector = json.dumps(list(m.observe_selector))
        raise RollbackConflict(
            f"the entry {selector} stays in {m.observe_path}: it does not hold the value that SetMyVibe wrote"
        )
    services.processes.run_cli(CliSpec(argv=m.inverse_argv, cwd=m.inverse_cwd))
    if m.observe_file_created:
        _remove_created_file_if_empty(m.observe_path, services)


def _is_hollow(value: JsonValue) -> bool:
    if isinstance(value, dict):
        return all(_is_hollow(v) for v in value.values())
    return isinstance(value, list) and not value


def _remove_created_file_if_empty(path: Path, services: Services) -> None:
    data = services.files.read_bytes(path)
    if data is None:
        return
    try:
        document = JsonDocument.parse(data)
    except CodecError:
        return
    content = document.get(())
    if not isinstance(content, Missing) and _is_hollow(content):
        services.files.delete_file(path)


def rollback_mutations(journal: Journal, committed: Sequence[int], services: Services) -> None:
    """Undo every mutation that can be undone, then raise one RollbackConflict that names each target that stays."""
    done = set(committed)
    uncertain = (max(done) + 1) if done else 0
    indexes = sorted({*done, uncertain})
    by_index = {m.index: m for m in journal.mutations}
    remaining: list[str] = []
    for index in reversed(indexes):
        m = by_index.get(index)
        if m is None:
            continue
        try:
            if isinstance(m, FileMutation):
                _undo_file(m, services)
            elif isinstance(m, TreeMutation):
                _undo_tree(m, services)
            else:
                _undo_cli(m, services, committed=index in done)
        except (RollbackConflict, SetmyvibeError, OSError) as exc:
            if str(exc) not in remaining:
                remaining.append(str(exc))
    if remaining:
        raise RollbackConflict("; ".join(remaining))
