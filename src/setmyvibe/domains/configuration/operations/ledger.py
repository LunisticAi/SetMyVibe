from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

from setmyvibe.contracts import Env, InvalidInputError, JsonValue, Location, Operation, Services, Strategy
from setmyvibe.domains.configuration.operations.state import StatePaths, lock_timeout

RecordKey = tuple[str, str, str]


def _mapping(raw: JsonValue, name: str) -> dict[str, JsonValue]:
    if not isinstance(raw, dict):
        raise InvalidInputError(f"{name} must be a mapping")
    return raw


def _list(raw: JsonValue, name: str) -> list[JsonValue]:
    if not isinstance(raw, list):
        raise InvalidInputError(f"{name} must be a list")
    return raw


def _strings(raw: JsonValue, name: str) -> tuple[str, ...]:
    items = _list(raw, name)
    if not all(isinstance(item, str) for item in items):
        raise InvalidInputError(f"{name} must be a list of strings")
    return tuple(cast(list[str], items))


def _selector(raw: JsonValue) -> tuple[str | int, ...]:
    items = _list(raw, "selector")
    if not all(isinstance(item, str | int) for item in items):
        raise InvalidInputError("selector must be a list of strings and numbers")
    return tuple(cast(list[str | int], items))


@dataclass(frozen=True, slots=True, kw_only=True)
class LedgerRecord:
    owner: str
    resource_id: str
    kind: str
    host_ids: tuple[str, ...]
    scope: str
    strategy: str
    path: Path
    selector: tuple[str | int, ...]
    operation: str
    content_hash: str
    hints: Mapping[str, JsonValue] = field(default_factory=dict[str, JsonValue])
    vibe_digest: str = ""
    version: str = ""
    applied_at: str = ""

    def location(self) -> Location:
        return Location(strategy=Strategy(self.strategy), path=self.path, selector=self.selector)

    def location_key(self) -> str:
        return self.location().key()

    @property
    def slot(self) -> int:
        slot = self.hints.get("slot", 0)
        return slot if isinstance(slot, int) else 0

    def record_key(self) -> RecordKey:
        return (self.owner, self.resource_id, f"{self.location_key()}@{self.slot}")

    def to_json(self) -> JsonValue:
        return {
            "owner": self.owner,
            "resource_id": self.resource_id,
            "kind": self.kind,
            "host_ids": list(self.host_ids),
            "scope": self.scope,
            "strategy": self.strategy,
            "path": self.path.as_posix(),
            "selector": list(self.selector),
            "operation": self.operation,
            "content_hash": self.content_hash,
            "hints": dict(self.hints),
            "vibe_digest": self.vibe_digest,
            "version": self.version,
            "applied_at": self.applied_at,
        }

    @classmethod
    def from_json(cls, raw: JsonValue) -> LedgerRecord:
        raw = _mapping(raw, "ledger record")
        return cls(
            owner=str(raw["owner"]),
            resource_id=str(raw["resource_id"]),
            kind=str(raw["kind"]),
            host_ids=_strings(raw["host_ids"], "host_ids"),
            scope=str(raw["scope"]),
            strategy=Strategy(str(raw["strategy"])).value,
            path=Path(str(raw["path"])),
            selector=_selector(raw["selector"]),
            operation=Operation(str(raw["operation"])).value,
            content_hash=str(raw["content_hash"]),
            hints=_mapping(raw.get("hints", {}), "hints"),
            vibe_digest=str(raw.get("vibe_digest", "")),
            version=str(raw.get("version", "")),
            applied_at=str(raw.get("applied_at", "")),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class VibeRegistration:
    digest: str
    vibe: JsonValue
    host_ids: tuple[str, ...]
    scope: str
    applied_at: str

    def to_json(self) -> JsonValue:
        return {
            "digest": self.digest,
            "vibe": self.vibe,
            "host_ids": list(self.host_ids),
            "scope": self.scope,
            "applied_at": self.applied_at,
        }

    @classmethod
    def from_json(cls, raw: JsonValue) -> VibeRegistration:
        raw = _mapping(raw, "ledger vibe registration")
        return cls(
            digest=str(raw["digest"]),
            vibe=raw["vibe"],
            host_ids=_strings(raw["host_ids"], "host_ids"),
            scope=str(raw["scope"]),
            applied_at=str(raw["applied_at"]),
        )


@dataclass(frozen=True, slots=True)
class Ledger:
    records: tuple[LedgerRecord, ...] = ()
    vibes: Mapping[str, VibeRegistration] = field(default_factory=dict[str, VibeRegistration])

    @classmethod
    def load(cls, paths: StatePaths) -> Ledger:
        try:
            data = cast(JsonValue, json.loads(paths.ledger.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return cls()
        except (OSError, ValueError, RecursionError) as exc:
            raise InvalidInputError(f"The ledger {paths.ledger} is not valid: {exc}") from exc
        return cls.from_json(data, source=str(paths.ledger))

    @classmethod
    def from_json(cls, data: JsonValue, *, source: str = "ledger") -> Ledger:
        try:
            if not isinstance(data, dict) or data.get("schema") != 1:
                raise ValueError("unsupported schema")
            records = tuple(LedgerRecord.from_json(r) for r in _list(data.get("records", []), "records"))
            vibes = {k: VibeRegistration.from_json(v) for k, v in _mapping(data.get("vibes", {}), "vibes").items()}
        except (InvalidInputError, ValueError, KeyError, TypeError) as exc:
            raise InvalidInputError(f"The ledger {source} is not valid: {exc}") from exc
        return cls(records=records, vibes=vibes)

    def for_owner(self, owner: str, scope_key: str | None = None) -> tuple[LedgerRecord, ...]:
        return tuple(r for r in self.records if r.owner == owner and (scope_key is None or r.scope == scope_key))

    def at_location(self, location_key: str) -> tuple[LedgerRecord, ...]:
        return tuple(r for r in self.records if r.location_key() == location_key)

    def with_changes(
        self,
        *,
        add: Iterable[LedgerRecord] = (),
        drop: Collection[RecordKey] = (),
        vibes: Mapping[str, VibeRegistration | None] | None = None,
    ) -> Ledger:
        added = {r.record_key(): r for r in add}
        dropped = set(drop)
        kept: list[LedgerRecord] = []
        for record in self.records:
            key = record.record_key()
            if key in added:
                kept.append(added.pop(key))
            elif key not in dropped:
                kept.append(record)
        kept.extend(added.values())
        new_vibes = dict(self.vibes)
        for owner, registration in (vibes or {}).items():
            if registration is None:
                new_vibes.pop(owner, None)
            else:
                new_vibes[owner] = registration
        return Ledger(records=tuple(kept), vibes=new_vibes)

    def to_json(self) -> JsonValue:
        return {
            "schema": 1,
            "records": [r.to_json() for r in self.records],
            "vibes": {k: v.to_json() for k, v in sorted(self.vibes.items())},
        }

    def save(self, paths: StatePaths, services: Services) -> None:
        paths.ensure(services)
        text = json.dumps(self.to_json(), indent=2, ensure_ascii=False) + "\n"
        services.files.atomic_write(paths.ledger, text.encode("utf-8"), secret=True)


def ledger_lock(paths: StatePaths, env: Env, services: Services) -> AbstractContextManager[object]:
    paths.ensure(services)
    return services.files.lock(paths.ledger_lock_path, timeout=lock_timeout(env))
