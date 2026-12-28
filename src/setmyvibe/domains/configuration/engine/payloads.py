from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import cast

from setmyvibe.contracts import Detection, JsonValue
from setmyvibe.domains.configuration.contracts import (
    Change,
    DoctorReport,
    PendingJournal,
    Plan,
    RecoveryReport,
    StatusRow,
)
from setmyvibe.domains.configuration.engine.digest import plan_digest, sync_digest
from setmyvibe.domains.configuration.engine.redaction import redact_command, redact_text, render_diff, summarize
from setmyvibe.shared.engine.envelope import envelope


def change_payload(change: Change) -> dict[str, JsonValue]:
    before = change.before
    after = change.after if change.status.value != "remove" else None
    selector = change.location.selector
    diff = render_diff(before, after, selector)
    return {
        "host_ids": list(change.host_ids),
        "scope": change.scope.key(),
        "resource_id": change.resource_id,
        "kind": change.kind.value,
        "status": change.status.value,
        "location": {
            "strategy": change.location.strategy.value,
            "path": change.location.path.as_posix(),
            "selector": list(change.location.selector),
        },
        "diff": diff,
        "before": summarize(change.before, selector) if change.before is not None else None,
        "shell_command": redact_command(change.shell_command) if change.shell_command is not None else None,
        "reason": redact_text(change.reason) if change.reason is not None else None,
        "notes": [redact_text(note) for note in change.notes],
        "legacy": change.legacy,
    }


def plan_object(plan: Plan) -> dict[str, JsonValue]:
    return {
        "owner": plan.owner,
        "scope": plan.scope.key(),
        "hosts": list(plan.host_ids),
        "plan_digest": plan_digest(plan),
        "changes": [change_payload(c) for c in plan.changes],
        "summary": cast(JsonValue, plan.summary()),
        "next_steps": list(plan.next_steps),
    }


def plan_payload(command: str, plan: Plan, log_path: str | None = None, *, applied: bool) -> dict[str, JsonValue]:
    payload = envelope(command, log_path=log_path)
    payload.update(plan_object(plan))
    payload["applied"] = applied
    return payload


def detections_payload(detections: Sequence[Detection], matrix: str | None = None) -> dict[str, JsonValue]:
    payload = envelope("hosts")
    payload["detections"] = [
        {
            "host_id": d.host_id,
            "display_name": d.display_name,
            "installed": d.installed,
            "configurable": d.configurable,
            "version": d.version,
            "executable": d.executable.as_posix() if d.executable else None,
            "config_root": d.config_root.as_posix(),
            "reasons": list(d.reasons),
        }
        for d in detections
    ]
    if matrix is not None:
        payload["matrix"] = matrix
    return payload


def render_payload(host_id: str, display_name: str, entries: list[dict[str, JsonValue]]) -> dict[str, JsonValue]:
    payload = envelope("render")
    payload["host_id"] = host_id
    payload["display_name"] = display_name
    payload["entries"] = cast(JsonValue, entries)
    return payload


def skill_folders_payload(folders: Mapping[Path, Sequence[str]]) -> dict[str, JsonValue]:
    payload = envelope("skill_folders")
    payload["folders"] = [{"path": path.as_posix(), "host_ids": list(ids)} for path, ids in folders.items()]
    return payload


def pending_object(journal: PendingJournal) -> JsonValue:
    return {
        "operation_id": journal.operation_id,
        "scope": journal.scope,
        "state": journal.state,
        "path": journal.path.as_posix(),
    }


def status_payload(rows: Sequence[StatusRow], pending: Sequence[PendingJournal] = ()) -> dict[str, JsonValue]:
    payload = envelope("status")
    payload["pending_journals"] = [pending_object(j) for j in pending]
    payload["rows"] = [
        {
            "host_ids": list(r.host_ids),
            "scope": r.scope,
            "resource_id": r.resource_id,
            "state": r.state,
            "path": r.path.as_posix(),
        }
        for r in rows
    ]
    return payload


def doctor_payload(report: DoctorReport) -> dict[str, JsonValue]:
    payload = envelope("doctor")
    payload["ok"] = report.ok
    payload["checks"] = [
        {"name": c.name, "host_id": c.host_id, "resource_id": c.resource_id, "ok": c.ok, "detail": c.detail}
        for c in report.checks
    ]
    return payload


def recover_payload(report: RecoveryReport) -> dict[str, JsonValue]:
    payload = envelope("recover")
    payload["recovered"] = [{"operation_id": op, "action": action} for op, action in report.recovered]
    payload["pending_journals"] = [pending_object(j) for j in report.pending]
    return payload


def sync_payload(plans: Sequence[Plan], applied: bool) -> dict[str, JsonValue]:
    payload = envelope("sync")
    payload["plans"] = [plan_object(p) for p in plans]
    payload["applied"] = applied
    payload["plan_digest"] = sync_digest(plans)
    return payload
