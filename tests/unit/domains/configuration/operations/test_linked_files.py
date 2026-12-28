from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

import pytest

from setmyvibe.contracts import Instructions, LegacyEntry, McpServer, Scope, ScopeKind, Vibe
from setmyvibe.domains.configuration.contracts import ChangeStatus
from setmyvibe.domains.configuration.operations.status import owner_status
from setmyvibe.shared.engine.hosts import claude, codex
from setmyvibe.shared.engine.hosts.base import Host
from tests.fakes.host import FAKE
from tests.fakes.probe import FakeProbe
from tests.fakes.world import World

SERVER = McpServer(name="s", command="srv", args=("a",))
RULES = Instructions(id="base", content="Check every claim.")


def _link(link: Path, target: Path, *, folder: bool = False) -> None:
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(target, link, target_is_directory=folder)
    except OSError:
        pytest.skip("symbolic links are not available")


def _second_fake() -> Host:
    return replace(FAKE, id="fake2", display_name="Fake2", root=lambda env: env.home / ".fake2")


def test_apply_writes_through_a_linked_file_and_keeps_the_link(tmp_path: Path) -> None:
    world = World([FAKE])
    real = tmp_path / "dotfiles" / "config.jsonc"
    real.parent.mkdir()
    real.write_text("{}\n")
    link = world.home / ".fake" / "config.jsonc"
    _link(link, real)
    plan = world.plan(Vibe(owner="o", resources=(SERVER,)))
    (change,) = plan.changes
    assert change.status is ChangeStatus.CREATE
    assert change.location.path == real
    assert f"writes through the link {link}" in " ".join(change.notes)
    world.apply(plan)
    assert link.is_symlink() and link.resolve() == real
    assert '"s"' in real.read_text()
    (row,) = owner_status("o", world.ledger(), services=world.services)
    assert row.state == "ok"
    assert world.plan(Vibe(owner="o", resources=(SERVER,))).changes[0].status is ChangeStatus.KEEP
    world.apply(world.remove_plan("o"))
    assert link.is_symlink() and real.read_text() == "{}\n"


def test_two_agents_that_link_to_one_file_share_one_block(tmp_path: Path) -> None:
    world = World([FAKE, _second_fake()])
    real = tmp_path / "prompts" / "RULES.md"
    real.parent.mkdir()
    real.write_text("# Mine\n")
    _link(world.home / ".fake" / "RULES.md", real)
    _link(world.home / ".fake2" / "RULES.md", real)
    plan = world.plan(Vibe(owner="o", resources=(RULES,)))
    (change,) = plan.changes
    assert change.status is ChangeStatus.CREATE and change.host_ids == ("fake", "fake2")
    assert change.location.path == real
    world.apply(plan)
    text = real.read_text()
    assert text.startswith("# Mine\n") and text.count("Check every claim.") == 1
    assert (world.home / ".fake" / "RULES.md").is_symlink() and (world.home / ".fake2" / "RULES.md").is_symlink()
    world.apply(world.remove_plan("o"))
    assert real.read_text() == "# Mine\n"


def test_link_chain_resolves_to_the_final_file(tmp_path: Path) -> None:
    world = World([FAKE])
    real = tmp_path / "real" / "RULES.md"
    real.parent.mkdir()
    real.write_text("")
    middle = tmp_path / "middle" / "RULES.md"
    _link(middle, real)
    _link(world.home / ".fake" / "RULES.md", middle)
    plan = world.plan(Vibe(owner="o", resources=(RULES,)))
    assert plan.changes[0].location.path == real
    world.apply(plan)
    assert "Check every claim." in real.read_text() and middle.is_symlink()


def test_dangling_link_creates_its_target(tmp_path: Path) -> None:
    world = World([FAKE])
    real = tmp_path / "not-yet" / "RULES.md"
    link = world.home / ".fake" / "RULES.md"
    _link(link, real)
    plan = world.plan(Vibe(owner="o", resources=(RULES,)))
    (change,) = plan.changes
    assert change.status is ChangeStatus.CREATE and change.location.path == real
    world.apply(plan)
    assert link.is_symlink() and "Check every claim." in link.read_text()
    world.apply(world.remove_plan("o"))
    assert link.is_symlink() and not real.exists()


def test_link_to_a_folder_is_blocked(tmp_path: Path) -> None:
    world = World([FAKE])
    folder = tmp_path / "folder"
    folder.mkdir()
    _link(world.home / ".fake" / "RULES.md", folder, folder=True)
    (change,) = world.plan(Vibe(owner="o", resources=(RULES,))).changes
    assert change.status is ChangeStatus.BLOCKED
    assert change.reason == f"{world.home / '.fake' / 'RULES.md'} links to the folder {folder}, not to a file"


def test_link_loop_is_blocked(tmp_path: Path) -> None:
    world = World([FAKE])
    a = world.home / ".fake" / "RULES.md"
    b = tmp_path / "loop" / "RULES.md"
    _link(b, a)
    _link(a, b)
    (change,) = world.plan(Vibe(owner="o", resources=(RULES,))).changes
    assert change.status is ChangeStatus.BLOCKED
    assert change.reason == f"{a} is a symbolic link loop"


def test_linked_agent_folder_is_inside_the_agent_root(tmp_path: Path) -> None:
    world = World([FAKE])
    dotfiles = tmp_path / "dotfiles" / "fake"
    dotfiles.mkdir(parents=True)
    _link(world.home / ".fake", dotfiles, folder=True)
    plan = world.plan(Vibe(owner="o", resources=(SERVER,)))
    assert plan.changes[0].status is ChangeStatus.CREATE
    world.apply(plan)
    assert '"s"' in (dotfiles / "config.jsonc").read_text()


def test_legacy_entry_in_a_linked_file_is_removed_through_the_link(tmp_path: Path) -> None:
    world = World([FAKE])
    real = tmp_path / "dotfiles" / "config.jsonc"
    real.parent.mkdir()
    real.write_text('{"servers": {"old": {"command": "x"}}}\n')
    link = world.home / ".fake" / "config.jsonc"
    _link(link, real)
    legacy = LegacyEntry(host="fake", file="config", selector=("servers", "old"), match={"command": "x"})
    plan = world.plan(Vibe(owner="o", resources=(), legacy=(legacy,)))
    (change,) = plan.changes
    assert change.status is ChangeStatus.REMOVE and change.location.path == real
    world.apply(plan)
    assert link.is_symlink() and '"old"' not in real.read_text()


def test_relative_link_is_followed(tmp_path: Path) -> None:
    world = World([FAKE])
    real = world.home / ".fake" / "real" / "RULES.md"
    real.parent.mkdir(parents=True)
    real.write_text("")
    _link(world.home / ".fake" / "RULES.md", Path("real") / "RULES.md")
    plan = world.plan(Vibe(owner="o", resources=(RULES,)))
    assert plan.changes[0].location.path == real.resolve()
    world.apply(plan)
    assert "Check every claim." in real.read_text()


def test_project_claude_md_linked_to_agents_md_gets_one_block(tmp_path: Path) -> None:
    world = World([claude.CLAUDE, codex.CODEX], probe=FakeProbe(executables={"claude", "codex"}))
    project = tmp_path / "proj"
    agents = project / "AGENTS.md"
    project.mkdir()
    agents.write_text("# Project\n")
    _link(project / "CLAUDE.md", Path("AGENTS.md"))
    scope = Scope(kind=ScopeKind.PROJECT, project=project)
    plan = world.plan(Vibe(owner="o", resources=(RULES,)), scope=scope)
    (change,) = [c for c in plan.changes if c.kind.value == "instructions"]
    assert change.host_ids == ("claude", "codex") and change.location.path == agents.resolve()
    world.apply(plan)
    assert agents.read_text().count("Check every claim.") == 1 and (project / "CLAUDE.md").is_symlink()


def test_a_linked_vibe_file_is_written_through_the_link(tmp_path: Path) -> None:
    files = World([FAKE]).services.files
    real = tmp_path / "dotfiles" / "setmyvibe.toml"
    real.parent.mkdir()
    link = tmp_path / "setmyvibe.toml"
    _link(link, real)
    files.atomic_write(link, b'owner = "user"\n', secret=True)
    assert link.is_symlink() and real.read_text() == 'owner = "user"\n'
