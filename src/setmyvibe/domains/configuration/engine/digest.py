"""The identity of a plan, equal for two plans of the same vibe and the same files."""

from __future__ import annotations

from collections.abc import Sequence

from setmyvibe.contracts import JsonValue
from setmyvibe.domains.configuration.contracts import Change, Plan
from setmyvibe.shared.engine.hashing import content_hash


def _change_identity(c: Change) -> list[JsonValue]:
    return [
        c.resource_id,
        c.kind.value,
        list[JsonValue](c.host_ids),
        c.scope.key(),
        c.location.key(),
        c.slot,
        c.status.value,
        c.prior_hash,
        c.prior_file_hash,
        c.desired_hash,
        c.shell_command,
        list[JsonValue](c.notes),
    ]


def plan_digest(plan: Plan) -> str:
    """The identity of a plan: equal for two plans of the same vibe and the same files."""
    body: dict[str, JsonValue] = {
        "owner": plan.owner,
        "scope": plan.scope.key(),
        "hosts": list[JsonValue](plan.host_ids),
        "take_over": list[JsonValue](sorted(plan.take_over)),
        "changes": [_change_identity(c) for c in plan.changes],
    }
    return content_hash(body)


def sync_digest(plans: Sequence[Plan]) -> str:
    return content_hash([plan_digest(p) for p in plans])
