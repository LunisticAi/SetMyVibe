from __future__ import annotations

import contextlib
import json
import os
import shutil
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import cast

from setmyvibe.contracts import JsonValue, Services
from setmyvibe.domains.configuration.operations.state import StatePaths


class JournalState(StrEnum):
    PREPARED = "prepared"
    COMMITTING = "committing"
    VERIFIED = "verified"


@dataclass(frozen=True, slots=True, kw_only=True)
class FileMutation:
    index: int
    destination: Path
    expected_prior_hash: str | None
    desired_hash: str | None
    stage_path: Path | None = None
    backup_path: Path | None = None
    mode: int | None = None
    kind: str = "file"


@dataclass(frozen=True, slots=True, kw_only=True)
class TreeMutation:
    index: int
    operation: str
    destination: Path
    spec: dict[str, JsonValue] | None
    expected_prior_state: str | None
    desired_state: str | None
    backup_path: Path | None = None
    hints: dict[str, JsonValue] = field(default_factory=dict[str, JsonValue])
    kind: str = "tree"


@dataclass(frozen=True, slots=True, kw_only=True)
class CliMutation:
    index: int
    argv: tuple[str, ...]
    cwd: Path | None
    inverse_argv: tuple[str, ...]
    inverse_cwd: Path | None
    observe_path: Path
    observe_selector: tuple[str | int, ...]
    expected_present: bool
    expected_after: JsonValue = None
    observe_file_created: bool = False
    kind: str = "cli"


Mutation = FileMutation | TreeMutation | CliMutation


def _opt(path: Path | None) -> str | None:
    return None if path is None else path.as_posix()


def _path(raw: JsonValue) -> Path | None:
    return None if raw is None else Path(str(raw))


def mutation_to_json(m: Mutation) -> JsonValue:
    if isinstance(m, FileMutation):
        return {
            "index": m.index,
            "kind": "file",
            "destination": m.destination.as_posix(),
            "expected_prior_hash": m.expected_prior_hash,
            "desired_hash": m.desired_hash,
            "stage_path": _opt(m.stage_path),
            "backup_path": _opt(m.backup_path),
            "mode": m.mode,
        }
    if isinstance(m, TreeMutation):
        return {
            "index": m.index,
            "kind": "tree",
            "operation": m.operation,
            "destination": m.destination.as_posix(),
            "spec": m.spec,
            "expected_prior_state": m.expected_prior_state,
            "desired_state": m.desired_state,
            "backup_path": _opt(m.backup_path),
            "hints": m.hints,
        }
    return {
        "index": m.index,
        "kind": "cli",
        "argv": list(m.argv),
        "cwd": _opt(m.cwd),
        "inverse_argv": list(m.inverse_argv),
        "inverse_cwd": _opt(m.inverse_cwd),
        "observe_path": m.observe_path.as_posix(),
        "observe_selector": list(m.observe_selector),
        "expected_present": m.expected_present,
        "expected_after": m.expected_after,
        "observe_file_created": m.observe_file_created,
    }


def _mapping(raw: JsonValue) -> dict[str, JsonValue]:
    if not isinstance(raw, dict):
        raise ValueError("a journal value must be a mapping")
    return raw


def _argv(raw: JsonValue) -> tuple[str, ...]:
    if not isinstance(raw, list) or not raw:
        raise ValueError("a journal command must be a list that is not empty")
    return tuple(str(item) for item in raw)


def mutation_from_json(raw: JsonValue) -> Mutation:
    raw = _mapping(raw)
    kind = raw["kind"]
    index = raw["index"]
    if not isinstance(index, int):
        raise ValueError("a journal index must be a number")
    if kind == "file":
        return FileMutation(
            index=index,
            destination=Path(str(raw["destination"])),
            expected_prior_hash=cast("str | None", raw["expected_prior_hash"]),
            desired_hash=cast("str | None", raw["desired_hash"]),
            stage_path=_path(raw["stage_path"]),
            backup_path=_path(raw["backup_path"]),
            mode=cast("int | None", raw["mode"]),
        )
    if kind == "tree":
        return TreeMutation(
            index=index,
            operation=str(raw["operation"]),
            destination=Path(str(raw["destination"])),
            spec=cast("dict[str, JsonValue] | None", raw["spec"]),
            expected_prior_state=cast("str | None", raw["expected_prior_state"]),
            desired_state=cast("str | None", raw["desired_state"]),
            backup_path=_path(raw["backup_path"]),
            hints=_mapping(raw.get("hints", {})),
        )
    if kind != "cli":
        raise ValueError(f"unknown mutation kind: {kind}")
    return CliMutation(
        index=index,
        argv=_argv(raw["argv"]),
        cwd=_path(raw["cwd"]),
        inverse_argv=_argv(raw["inverse_argv"]),
        inverse_cwd=_path(raw["inverse_cwd"]),
        observe_path=Path(str(raw["observe_path"])),
        observe_selector=tuple(cast(list[str | int], raw["observe_selector"])),
        expected_present=bool(raw["expected_present"]),
        expected_after=raw["expected_after"],
        observe_file_created=bool(raw.get("observe_file_created", False)),
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class Journal:
    operation_id: str
    created_at: str
    state: JournalState
    mutations: tuple[Mutation, ...]
    ledger_after: JsonValue
    host_roots: tuple[Path, ...]
    scope: str = ""
    """The scope key of the plan. An empty key (a journal without a scope) belongs to every scope."""

    def to_json(self) -> JsonValue:
        return {
            "operation_id": self.operation_id,
            "created_at": self.created_at,
            "state": self.state.value,
            "mutations": [mutation_to_json(m) for m in self.mutations],
            "ledger_after": self.ledger_after,
            "host_roots": [p.as_posix() for p in self.host_roots],
            "scope": self.scope,
        }

    @classmethod
    def from_json(cls, raw: JsonValue) -> Journal:
        raw = _mapping(raw)
        return cls(
            operation_id=str(raw["operation_id"]),
            created_at=str(raw["created_at"]),
            state=JournalState(str(raw["state"])),
            mutations=tuple(mutation_from_json(m) for m in cast(list[JsonValue], raw["mutations"])),
            ledger_after=raw["ledger_after"],
            host_roots=tuple(Path(str(p)) for p in cast(list[str], raw["host_roots"])),
            scope=str(raw.get("scope", "")),
        )


_last_microsecond = 0
_id_lock = threading.Lock()


def new_operation_id() -> str:
    """A time-ordered id. The microsecond only increases within a process, also on a coarse clock (Windows)."""
    global _last_microsecond
    with _id_lock:
        _last_microsecond = max(time.time_ns() // 1000, _last_microsecond + 1)
        seconds, microsecond = divmod(_last_microsecond, 1_000_000)
    stamp = datetime.fromtimestamp(seconds, UTC).replace(microsecond=microsecond)
    return f"{stamp:%Y%m%dT%H%M%S%fZ}-{uuid.uuid4().hex[:8]}"


def _folder(paths: StatePaths, operation_id: str) -> Path:
    return paths.journal / operation_id


def write_journal(paths: StatePaths, journal: Journal, services: Services) -> None:
    folder = _folder(paths, journal.operation_id)
    services.files.atomic_write(
        folder / "journal.json",
        json.dumps(journal.to_json(), indent=2, ensure_ascii=False).encode("utf-8"),
        secret=True,
    )


def load_journal(paths: StatePaths, operation_id: str) -> Journal:
    raw = json.loads((_folder(paths, operation_id) / "journal.json").read_text(encoding="utf-8"))
    return Journal.from_json(raw)


def set_state(paths: StatePaths, operation_id: str, state: JournalState, services: Services) -> None:
    journal = load_journal(paths, operation_id)
    write_journal(
        paths,
        Journal(
            operation_id=journal.operation_id,
            created_at=journal.created_at,
            state=state,
            mutations=journal.mutations,
            ledger_after=journal.ledger_after,
            host_roots=journal.host_roots,
            scope=journal.scope,
        ),
        services,
    )


def append_progress(paths: StatePaths, operation_id: str, index: int) -> None:
    target = _folder(paths, operation_id) / "progress.jsonl"
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("ab") as handle:
        handle.write(json.dumps({"committed": index}).encode("utf-8") + b"\n")
        handle.flush()
        os.fsync(handle.fileno())


def read_progress(paths: StatePaths, operation_id: str) -> list[int]:
    target = _folder(paths, operation_id) / "progress.jsonl"
    try:
        raw = target.read_bytes()
    except FileNotFoundError:
        return []
    done: list[int] = []
    for line in raw.split(b"\n")[:-1]:
        with contextlib.suppress(ValueError, KeyError, TypeError, RecursionError):
            done.append(int(json.loads(line)["committed"]))
    return done


def list_journals(paths: StatePaths) -> list[str]:
    if not paths.journal.exists():
        return []
    return sorted(p.name for p in paths.journal.iterdir() if (p / "journal.json").exists())


def delete_journal(paths: StatePaths, operation_id: str) -> None:
    shutil.rmtree(_folder(paths, operation_id), ignore_errors=True)


def stage_path(paths: StatePaths, operation_id: str, index: int) -> Path:
    return _folder(paths, operation_id) / "stage" / str(index)
