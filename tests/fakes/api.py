"""The engine entry points that tests call without Stackemic: plan, apply, remove, recover over real services."""

from __future__ import annotations

from collections.abc import Collection

from setmyvibe.contracts import USER, Env, Scope, Services, Vibe
from setmyvibe.domains.configuration.contracts import ApplyResult, Plan, RecoveryReport
from setmyvibe.domains.configuration.operations.applier import apply_plan
from setmyvibe.domains.configuration.operations.ledger import Ledger
from setmyvibe.domains.configuration.operations.planner import build_plan, build_remove_plan
from setmyvibe.domains.configuration.operations.recovery import recover_all
from setmyvibe.domains.configuration.operations.state import StatePaths
from setmyvibe.shared.engine.hosts.registry import HostSelection, all_hosts
from tests.fakes.services import real_services


def plan(
    vibe: Vibe,
    *,
    env: Env,
    hosts: HostSelection = "installed",
    scope: Scope = USER,
    take_over: Collection[str] = (),
    services: Services | None = None,
) -> Plan:
    return build_plan(
        vibe,
        hosts=all_hosts(),
        selection=hosts,
        scope=scope,
        take_over=take_over,
        ledger=Ledger.load(StatePaths(env)),
        env=env,
        services=services or real_services(env),
    )


def remove(
    owner: str,
    *,
    env: Env,
    hosts: HostSelection = "all",
    scope: Scope = USER,
    take_over: Collection[str] = (),
    services: Services | None = None,
) -> Plan:
    return build_remove_plan(
        owner,
        hosts=all_hosts(),
        selection=hosts,
        scope=scope,
        take_over=take_over,
        ledger=Ledger.load(StatePaths(env)),
        env=env,
        services=services or real_services(env),
    )


def apply(plan: Plan, *, env: Env, services: Services | None = None) -> ApplyResult:
    used = services or real_services(env)
    return apply_plan(
        plan,
        hosts=all_hosts(),
        env=env,
        services=used,
        recover=lambda: recover_all(env=env, services=used),
    )


def recover(*, env: Env, services: Services | None = None) -> RecoveryReport:
    return recover_all(env=env, services=services or real_services(env))
