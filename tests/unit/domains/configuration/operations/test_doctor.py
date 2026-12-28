from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from setmyvibe.contracts import Artifact, Hook, HookEvent, McpServer, Skill, Vibe
from setmyvibe.domains.configuration.operations.doctor import Check, run_doctor
from tests.conftest import FakeCli
from tests.fakes.host import FAKE, FAKE_CLI, converting_hosts, manual_only_skill
from tests.fakes.probe import FakeProbe
from tests.fakes.world import World


def _skill(tmp_path: Path) -> Skill:
    folder = tmp_path / "src" / "sk"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("---\nname: sk\ndescription: Test skill.\n---\n")
    return Skill(id="sk", source=folder)


def _run(world: World, *, live: bool = False) -> list[Check]:
    report = run_doctor("o", world.ledger(), services=world.services, live=live)
    return list(report.checks)


def _names(checks: list[Check], ok: bool | None) -> set[str]:
    return {c.name for c in checks if c.ok is ok}


def test_healthy_setup(tmp_path: Path) -> None:
    hook = Hook(
        id="h",
        event=HookEvent.STOP,
        command=("python", "{artifact}"),
        artifacts={"*": Artifact(filename="x.py", content=b"print(1)\n")},
    )
    world = World([FAKE], probe=FakeProbe(executables={"srv", "python"}))
    world.apply(world.plan(Vibe(owner="o", resources=(McpServer(name="s", command="srv"), _skill(tmp_path), hook))))
    checks = _run(world)
    assert all(c.ok is not False for c in checks)
    assert {"config-parses", "skill-link", "artifact-compiles", "mcp-command"} <= _names(checks, True)


def test_config_does_not_parse(tmp_path: Path) -> None:
    world = World([FAKE])
    world.apply(world.plan(Vibe(owner="o", resources=(McpServer(name="s", command="srv"),))))
    (world.home / ".fake" / "config.jsonc").write_text("{ broken")
    assert "config-parses" in _names(_run(world), False)


def test_missing_command(tmp_path: Path) -> None:
    world = World([FAKE], probe=FakeProbe())
    world.apply(world.plan(Vibe(owner="o", resources=(McpServer(name="s", command="nothere"),))))
    assert "mcp-command" in _names(_run(world), False)


def test_hook_command_checked(tmp_path: Path) -> None:
    world = World([FAKE], probe=FakeProbe())
    world.apply(world.plan(Vibe(owner="o", resources=(Hook(id="h", event=HookEvent.STOP, command=("nothere", "x")),))))
    assert "hook-command" in _names(_run(world), False)


def test_broken_skill_link(tmp_path: Path) -> None:
    world = World([FAKE])
    skill = _skill(tmp_path)
    world.apply(world.plan(Vibe(owner="o", resources=(skill,))))
    link = world.home / ".shared-skills" / "sk"
    (link / "SKILL.md").unlink()
    assert "skill-link" in _names(_run(world), False)


def test_artifact_syntax_error(tmp_path: Path) -> None:
    hook = Hook(
        id="h",
        event=HookEvent.STOP,
        command=("python", "{artifact}"),
        artifacts={"*": Artifact(filename="x.py", content=b"print(1)\n")},
    )
    world = World([FAKE], probe=FakeProbe(executables={"python"}))
    world.apply(world.plan(Vibe(owner="o", resources=(hook,))))
    (world.home / ".fake" / "hooks" / "o" / "x.py").write_text("def broken(:\n")
    assert "artifact-compiles" in _names(_run(world), False)


def test_live_uses_fake_claude(tmp_path: Path, fake_cli: FakeCli) -> None:
    world = World([FAKE_CLI])
    world.apply(world.plan(Vibe(owner="o", resources=(McpServer(name="s", command="srv"),)), selection=["fakecli"]))
    checks = _run(world, live=True)
    live = [c for c in checks if c.name == "mcp-live"]
    assert live and live[0].ok is None and "no live check for fakecli" in live[0].detail


def _skill_details(world: World) -> list[str]:
    return [c.detail for c in _run(world) if c.name == "skill-link" and c.ok is False]


@pytest.mark.needs_links
def test_skill_store_changed(tmp_path: Path) -> None:
    world = World([FAKE])
    world.apply(world.plan(Vibe(owner="o", resources=(_skill(tmp_path),))))
    link = world.home / ".shared-skills" / "sk"
    (link / "SKILL.md").write_text("edited")
    (detail,) = _skill_details(world)
    assert "changed since SetMyVibe installed it" in detail


@pytest.mark.needs_links
def test_skill_link_wrong_target(tmp_path: Path) -> None:
    world = World([FAKE])
    world.apply(world.plan(Vibe(owner="o", resources=(_skill(tmp_path),))))
    other = tmp_path / "other"
    other.mkdir()
    (other / "SKILL.md").write_text("x")
    link = world.home / ".shared-skills" / "sk"
    link.unlink()
    link.symlink_to(other, target_is_directory=True)
    (detail,) = _skill_details(world)
    assert "does not link to its store entry" in detail


@pytest.mark.needs_links
def test_skill_direct_link_reported(tmp_path: Path) -> None:
    world = World([FAKE])
    skill = _skill(tmp_path)
    world.apply(world.plan(Vibe(owner="o", resources=(skill,))))
    link = world.home / ".shared-skills" / "sk"
    link.unlink()
    link.symlink_to(skill.source, target_is_directory=True)
    ledger = world.ledger()
    (record,) = ledger.records
    hints = {k: v for k, v in record.hints.items() if k != "store"}
    ledger.with_changes(add=[replace(record, hints=hints)]).save(world.paths, world.services)
    (detail,) = _skill_details(world)
    assert "links into a source folder" in detail


def test_converted_skill_is_healthy(tmp_path: Path) -> None:
    world = World(converting_hosts())
    world.apply(world.plan(Vibe(owner="o", resources=(manual_only_skill(tmp_path),))))
    (check,) = [c for c in _run(world) if c.name == "skill-link"]
    assert check.ok is True
