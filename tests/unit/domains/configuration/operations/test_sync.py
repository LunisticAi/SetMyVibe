from __future__ import annotations

from pathlib import Path

from setmyvibe.contracts import McpServer, Vibe
from setmyvibe.domains.configuration.operations.sync import build_sync_plans
from tests.fakes.host import FAKE, FAKE_TOML
from tests.fakes.probe import FakeProbe
from tests.fakes.world import World

SERVER = McpServer(name="s", command="srv")


def _sync(world: World) -> tuple[object, ...]:
    return build_sync_plans(world.ledger(), hosts=world.hosts, env=world.env, services=world.services)


def test_new_host_gets_plan(tmp_path: Path) -> None:
    world = World([FAKE, FAKE_TOML], probe=FakeProbe())
    (world.home / ".fake").mkdir(parents=True)
    world.apply(world.plan(Vibe(owner="o", resources=(SERVER,)), selection="installed"))
    assert _sync(world) == ()
    (world.home / ".faketoml").mkdir()
    (plan,) = build_sync_plans(world.ledger(), hosts=world.hosts, env=world.env, services=world.services)
    assert plan.host_ids == ("faketoml",) and [c.status.value for c in plan.changes] == ["create"]
    world.apply(plan)
    assert world.ledger().vibes["o"].host_ids == ("fake", "faketoml")
    assert _sync(world) == ()


def test_no_new_host_no_plan(tmp_path: Path) -> None:
    world = World([FAKE], probe=FakeProbe())
    assert _sync(world) == ()
    (world.home / ".fake").mkdir(parents=True)
    world.apply(world.plan(Vibe(owner="o", resources=(SERVER,)), selection="installed"))
    assert _sync(world) == ()


def test_registration_union(tmp_path: Path) -> None:
    world = World([FAKE, FAKE_TOML])
    world.apply(world.plan(Vibe(owner="o", resources=(SERVER,)), selection=["fake"]))
    world.apply(world.plan(Vibe(owner="o", resources=(SERVER,)), selection=["faketoml"]))
    assert world.ledger().vibes["o"].host_ids == ("fake", "faketoml")
