from __future__ import annotations

from collections.abc import Sequence

from setmyvibe.contracts import Env, Services, Vibe, scope_from_key
from setmyvibe.domains.configuration.contracts import Plan
from setmyvibe.domains.configuration.operations.ledger import Ledger
from setmyvibe.domains.configuration.operations.planner import build_plan
from setmyvibe.shared.engine.hosts.base import Host
from setmyvibe.shared.engine.hosts.registry import detect_hosts


def build_sync_plans(ledger: Ledger, *, hosts: Sequence[Host], env: Env, services: Services) -> tuple[Plan, ...]:
    detections = {d.host_id: d for d in detect_hosts(hosts, env, services.processes, versions=False)}
    plans: list[Plan] = []
    for owner in sorted(ledger.vibes):
        registration = ledger.vibes[owner]
        new = [h.id for h in hosts if detections[h.id].configurable and h.id not in registration.host_ids]
        if not new:
            continue
        plans.append(
            build_plan(
                Vibe.from_json(registration.vibe),
                hosts=hosts,
                selection=new,
                scope=scope_from_key(registration.scope),
                take_over=(),
                ledger=ledger,
                env=env,
                services=services,
            )
        )
    return tuple(plans)
