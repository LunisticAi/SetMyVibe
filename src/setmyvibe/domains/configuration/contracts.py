"""Contracts of the configuration domain: plans, changes, and the results of its operations."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Literal

from setmyvibe.contracts import Edit, JsonValue, Location, Operation, ResourceKind, Scope, Vibe


class ChangeStatus(StrEnum):
    CREATE = "create"
    UPDATE = "update"
    KEEP = "keep"
    REMOVE = "remove"
    ADOPT = "adopt"
    CONFLICT = "conflict"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True, kw_only=True)
class Change:
    owner: str
    resource_id: str
    kind: ResourceKind
    host_ids: tuple[str, ...]
    scope: Scope
    location: Location
    status: ChangeStatus
    before: JsonValue | None = None
    after: JsonValue | None = None
    edits: tuple[Edit, ...] = ()
    prior_hash: str | None = None
    prior_file_hash: str | None = None
    desired_hash: str | None = None
    reason: str | None = None
    notes: tuple[str, ...] = ()
    legacy: bool = False
    shell_command: str | None = None
    operation: Operation | None = None
    slot: int = 0
    hints: Mapping[str, JsonValue] = field(default_factory=dict[str, JsonValue])
    unowned: bool = False
    """The destination is the declared source: setmyvibe records no ownership and never writes or deletes it."""

    def record_key(self) -> tuple[str, str, str]:
        return (self.owner, self.resource_id, f"{self.location.key()}@{self.slot}")


@dataclass(frozen=True, slots=True, kw_only=True)
class Plan:
    owner: str
    vibe: Vibe | None
    scope: Scope
    host_ids: tuple[str, ...]
    changes: tuple[Change, ...]
    next_steps: tuple[str, ...]
    take_over: frozenset[str] = frozenset()

    def _taken(self, change: Change) -> bool:
        return change.resource_id in self.take_over

    @property
    def conflicts(self) -> tuple[Change, ...]:
        return tuple(c for c in self.changes if c.status is ChangeStatus.CONFLICT)

    @property
    def blocked(self) -> tuple[Change, ...]:
        return tuple(c for c in self.changes if c.status is ChangeStatus.BLOCKED)

    @property
    def writes(self) -> tuple[Change, ...]:
        writing = (ChangeStatus.CREATE, ChangeStatus.UPDATE, ChangeStatus.REMOVE)
        return tuple(
            c for c in self.changes if c.status in writing or (c.status is ChangeStatus.CONFLICT and self._taken(c))
        )

    def summary(self) -> dict[str, int]:
        counts = {status.value: 0 for status in ChangeStatus}
        for change in self.changes:
            counts[change.status.value] += 1
        return counts


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    ok: bool | None
    detail: str
    host_id: str | None = None
    resource_id: str | None = None


@dataclass(frozen=True, slots=True)
class DoctorReport:
    checks: tuple[Check, ...]

    @property
    def ok(self) -> bool:
        return all(c.ok is not False for c in self.checks)


@dataclass(frozen=True, slots=True)
class PendingJournal:
    """A journal that waits for recovery. scope is the scope key of its apply; empty means every scope."""

    operation_id: str
    scope: str
    state: str
    path: Path


@dataclass(frozen=True, slots=True)
class RecoveryReport:
    recovered: tuple[tuple[str, Literal["rolled-back", "rolled-forward"]], ...] = ()
    pending: tuple[PendingJournal, ...] = ()


@dataclass(frozen=True, slots=True)
class StatusRow:
    host_ids: tuple[str, ...]
    scope: str
    resource_id: str
    state: Literal["ok", "drift", "missing", "conflict"]
    path: Path


@dataclass(frozen=True, slots=True)
class ApplyResult:
    operation_id: str
    changes: tuple[Change, ...]
    next_steps: tuple[str, ...]
    log_path: Path
