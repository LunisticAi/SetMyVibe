"""The two rules that make a write safe: the caller names the plan it reviewed, and no conflict is open."""

from __future__ import annotations

from collections.abc import Sequence

from setmyvibe.contracts import ConflictError, PlanStaleError
from setmyvibe.domains.configuration.contracts import Plan


def check_expected(expect: str, digest: str, plans: Sequence[Plan]) -> None:
    if expect != digest:
        raise PlanStaleError(
            "The plan changed after it was shown. Run the command without --expect and pass the new plan_digest."
        )
    conflicts = sorted({c.resource_id for p in plans for c in p.conflicts if c.resource_id not in p.take_over})
    if conflicts:
        raise ConflictError(
            "Conflicts need a decision: "
            + ", ".join(conflicts)
            + ". Pass --take-over RESOURCE_ID to overwrite one entry."
        )


def needs_apply(plan: Plan) -> bool:
    return bool(plan.writes) or any(c.status.value == "adopt" for c in plan.changes)
