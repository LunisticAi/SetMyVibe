from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from setmyvibe.contracts import McpServer, Skill, Vibe
from setmyvibe.domains.configuration.operations.status import owner_status
from tests.fakes.host import FAKE, converting_hosts, manual_only_skill
from tests.fakes.world import World

SERVER = McpServer(name="s", command="srv")


def _applied(owner: str = "o") -> World:
    world = World([FAKE])
    world.apply(world.plan(Vibe(owner=owner, resources=(SERVER,))))
    return world


def _state(world: World, owner: str = "o") -> str:
    (row,) = owner_status(owner, world.ledger(), services=world.services)
    return row.state


def test_ok(tmp_path: Path) -> None:
    assert _state(_applied()) == "ok"


def test_missing(tmp_path: Path) -> None:
    world = _applied()
    (world.home / ".fake" / "config.jsonc").write_text("{}\n")
    assert _state(world) == "missing"


def test_drift(tmp_path: Path) -> None:
    world = _applied()
    config = world.home / ".fake" / "config.jsonc"
    config.write_text(config.read_text().replace("srv", "edited"))
    assert _state(world) == "drift"


def test_conflict(tmp_path: Path) -> None:
    world = _applied()
    config = world.home / ".fake" / "config.jsonc"
    config.write_text(config.read_text().replace("srv", "edited"))
    ledger = world.ledger()
    foreign = replace(ledger.records[0], owner="p", content_hash="different")
    merged = ledger.with_changes(add=[foreign])
    assert owner_status("o", merged, services=world.services)[0].state == "conflict"


def test_rows_carry_identity(tmp_path: Path) -> None:
    world = _applied()
    (row,) = owner_status("o", world.ledger(), services=world.services)
    assert row.resource_id == "mcp:s" and row.host_ids == ("fake",) and row.scope == "user"
    assert row.path.name == "config.jsonc"


def _skill_world(tmp_path: Path) -> World:
    folder = tmp_path / "skills-src" / "sk"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("---\nname: sk\ndescription: Test skill.\n---\n")
    world = World([FAKE])
    world.apply(world.plan(Vibe(owner="o", resources=(Skill(id="sk", source=folder),))))
    return world


@pytest.mark.needs_links
def test_store_drift(tmp_path: Path) -> None:
    world = _skill_world(tmp_path)
    assert _state(world) == "ok"
    store = world.env.skill_store_entry("o", "sk", world.home / ".shared-skills" / "sk")
    (store / "SKILL.md").write_text("edited")
    assert _state(world) == "drift"


@pytest.mark.needs_links
def test_wrong_home_target(tmp_path: Path) -> None:
    world = _skill_world(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    link = world.home / ".shared-skills" / "sk"
    link.unlink()
    link.symlink_to(other, target_is_directory=True)
    assert _state(world) == "drift"


def test_converted_skill_status_is_ok(tmp_path: Path) -> None:
    world = World(converting_hosts())
    world.apply(world.plan(Vibe(owner="o", resources=(manual_only_skill(tmp_path),))))
    assert _state(world) == "ok"
