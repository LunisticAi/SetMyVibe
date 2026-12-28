"""Two agents whose skill folders are one folder through a symbolic link share one entry."""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from setmyvibe.contracts import USER, InstallMode, Scope, ScopeKind, Skill, Vibe
from setmyvibe.domains.configuration.contracts import ChangeStatus, Plan
from setmyvibe.shared.engine.hosts.claude import CLAUDE
from setmyvibe.shared.engine.hosts.codex import CODEX
from tests.fakes.probe import FakeProbe
from tests.fakes.world import World

pytestmark = pytest.mark.needs_links

HOSTS = ("claude", "codex")


def _claude_to_shared(root: Path) -> None:
    (root / ".agents" / "skills").mkdir(parents=True)
    (root / ".claude").mkdir()
    os.symlink(root / ".agents" / "skills", root / ".claude" / "skills", target_is_directory=True)


def _shared_to_claude(root: Path) -> None:
    (root / ".claude" / "skills").mkdir(parents=True)
    (root / ".agents").mkdir()
    os.symlink(root / ".claude" / "skills", root / ".agents" / "skills", target_is_directory=True)


def _both_to_a_third_folder(root: Path) -> None:
    (root / "my-skills").mkdir()
    for name in (".claude", ".agents"):
        (root / name).mkdir()
        os.symlink(root / "my-skills", root / name / "skills", target_is_directory=True)


LAYOUTS = (_claude_to_shared, _shared_to_claude, _both_to_a_third_folder)


def _world() -> World:
    return World([CLAUDE, CODEX], probe=FakeProbe(executables=set()))


def _skill(tmp_path: Path, mode: InstallMode | None, name: str = "source", **sources: Path) -> Skill:
    source = tmp_path / name / "sk"
    source.mkdir(parents=True)
    (source / "SKILL.md").write_text("---\nname: sk\ndescription: A skill.\n---\nUse it.\n", encoding="utf-8")
    return Skill(id="sk", source=source, install_mode=mode, sources=sources)


def _statuses(plan: Plan) -> list[ChangeStatus]:
    return [change.status for change in plan.changes]


@pytest.mark.parametrize("scope_kind", [ScopeKind.USER, ScopeKind.PROJECT])
@pytest.mark.parametrize("mode", [InstallMode.SYMLINK, InstallMode.COPY])
@pytest.mark.parametrize("layout", LAYOUTS)
def test_linked_folders_share_one_entry(
    layout: Callable[[Path], None], mode: InstallMode, scope_kind: ScopeKind, tmp_path: Path
) -> None:
    world = _world()
    root = world.home if scope_kind is ScopeKind.USER else tmp_path / "project"
    root.mkdir(exist_ok=True)
    scope = USER if scope_kind is ScopeKind.USER else Scope(kind=ScopeKind.PROJECT, project=root)
    layout(root)
    vibe = Vibe(owner="o", resources=(_skill(tmp_path, mode),))
    plan = world.plan(vibe, selection=HOSTS, scope=scope)
    assert _statuses(plan) == [ChangeStatus.CREATE]
    assert plan.changes[0].host_ids == HOSTS
    world.apply(plan)
    for folder in (".claude", ".agents"):
        assert (root / folder / "skills" / "sk" / "SKILL.md").is_file()
    assert _statuses(world.plan(vibe, selection=HOSTS, scope=scope)) == [ChangeStatus.KEEP]
    assert _statuses(world.plan(vibe, selection=("codex",), scope=scope)) == [ChangeStatus.KEEP]
    removal = world.remove_plan("o", selection=HOSTS, scope=scope)
    assert _statuses(removal) == [ChangeStatus.REMOVE]
    world.apply(removal)
    assert not os.path.lexists(root / ".claude" / "skills" / "sk")
    assert (root / ".claude" / "skills").is_dir() and (root / ".agents" / "skills").is_dir()


def test_two_sources_for_one_linked_folder_are_blocked(tmp_path: Path) -> None:
    world = _world()
    _claude_to_shared(world.home)
    other = _skill(tmp_path, None, "other").source
    plan = world.plan(Vibe(owner="o", resources=(_skill(tmp_path, None, codex=other),)), selection=HOSTS)
    assert sorted(_statuses(plan)) == [ChangeStatus.BLOCKED, ChangeStatus.CREATE]
    assert any("conflicts with claude" in (change.reason or "") for change in plan.changes)


@pytest.mark.parametrize("mode", [InstallMode.SYMLINK, InstallMode.COPY])
def test_folders_that_are_linked_after_the_apply_keep_the_skill(mode: InstallMode, tmp_path: Path) -> None:
    world = _world()
    for name in (".claude", ".agents"):
        (world.home / name / "skills").mkdir(parents=True)
    vibe = Vibe(owner="o", resources=(_skill(tmp_path, mode),))
    world.apply(world.plan(vibe, selection=HOSTS))
    shared = world.home / ".agents" / "skills"
    (shared / "sk").unlink() if (shared / "sk").is_symlink() else None
    if shared.exists():
        shared.rename(tmp_path / "old-shared")
    os.symlink(world.home / ".claude" / "skills", shared, target_is_directory=True)
    plan = world.plan(vibe, selection=HOSTS)
    assert sorted(_statuses(plan)) == [ChangeStatus.KEEP, ChangeStatus.REMOVE]
    world.apply(plan)
    assert (world.home / ".claude" / "skills" / "sk" / "SKILL.md").is_file()
    assert _statuses(world.plan(vibe, selection=HOSTS)) == [ChangeStatus.KEEP]
    world.apply(world.remove_plan("o", selection=HOSTS))
    assert not os.path.lexists(world.home / ".claude" / "skills" / "sk")


@pytest.mark.parametrize("first", ["codex", "claude"])
def test_remove_keeps_a_linked_skill_that_another_owner_records(first: str, tmp_path: Path) -> None:
    world = _world()
    _claude_to_shared(world.home)
    second = "claude" if first == "codex" else "codex"
    skill = _skill(tmp_path, InstallMode.COPY)
    world.apply(world.plan(Vibe(owner="a", resources=(replace(skill, hosts=(first,)),)), selection=HOSTS))
    world.apply(world.plan(Vibe(owner="b", resources=(replace(skill, hosts=(second,)),)), selection=HOSTS))
    removal = world.remove_plan("b", selection=HOSTS)
    assert [change.edits for change in removal.changes] == [()]
    world.apply(removal)
    assert (world.home / ".agents" / "skills" / "sk" / "SKILL.md").is_file()
    world.apply(world.remove_plan("a", selection=HOSTS))
    assert not os.path.lexists(world.home / ".agents" / "skills" / "sk")


def test_a_linked_skill_of_another_owner_is_a_conflict(tmp_path: Path) -> None:
    world = _world()
    _claude_to_shared(world.home)
    mine = replace(_skill(tmp_path, InstallMode.COPY), hosts=("codex",))
    world.apply(world.plan(Vibe(owner="a", resources=(mine,)), selection=HOSTS))
    other = _skill(tmp_path, InstallMode.COPY, "other")
    (other.source / "SKILL.md").write_text("---\nname: sk\ndescription: Another skill.\n---\nNo.\n", encoding="utf-8")
    plan = world.plan(Vibe(owner="b", resources=(replace(other, hosts=("claude",)),)), selection=HOSTS)
    assert _statuses(plan) == [ChangeStatus.CONFLICT] and plan.changes[0].reason == "owned by a"


@pytest.mark.parametrize("edited", [False, True])
@pytest.mark.parametrize("mode", [InstallMode.SYMLINK, InstallMode.COPY])
@pytest.mark.parametrize(("first", "link"), [("codex", "claude"), ("claude", "codex")])
def test_a_link_that_the_user_adds_later_keeps_the_ownership(
    first: str, link: str, mode: InstallMode, edited: bool, tmp_path: Path
) -> None:
    world = _world()
    folders = {"claude": world.home / ".claude" / "skills", "codex": world.home / ".agents" / "skills"}
    for folder in folders.values():
        folder.parent.mkdir()
    folders[first].mkdir()
    skill = _skill(tmp_path, mode)
    world.apply(world.plan(Vibe(owner="o", resources=(replace(skill, hosts=(first,)),)), selection=HOSTS))
    os.symlink(folders[first], folders[link], target_is_directory=True)
    if edited:
        text = "---\nname: sk\ndescription: New text.\n---\nUse it.\n"
        (skill.source / "SKILL.md").write_text(text, encoding="utf-8")
    vibe = Vibe(owner="o", resources=(skill,))
    plan = world.plan(vibe, selection=HOSTS)
    assert ChangeStatus.CONFLICT not in _statuses(plan)
    world.apply(plan)
    for folder in folders.values():
        assert (folder / "sk" / "SKILL.md").read_bytes() == (skill.source / "SKILL.md").read_bytes()
    assert _statuses(world.plan(vibe, selection=HOSTS)) == [ChangeStatus.KEEP]
    world.apply(world.remove_plan("o", selection=HOSTS))
    assert not os.path.lexists(folders[first] / "sk")


def test_a_source_that_links_to_the_destination_is_never_removed(tmp_path: Path) -> None:
    world = _world()
    own = world.home / ".claude" / "skills" / "sk"
    own.mkdir(parents=True)
    (own / "SKILL.md").write_text("---\nname: sk\ndescription: Mine.\n---\nUse it.\n", encoding="utf-8")
    source = tmp_path / "dot" / "sk"
    source.parent.mkdir()
    os.symlink(own, source, target_is_directory=True)
    vibe = Vibe(owner="o", resources=(Skill(id="sk", source=source, install_mode=InstallMode.COPY),))
    world.apply(world.plan(vibe, selection=("claude",)))
    world.apply(world.remove_plan("o", selection=("claude",)))
    assert (own / "SKILL.md").is_file()


@pytest.mark.parametrize("updated", [False, True])
def test_remove_keeps_a_skill_that_another_project_of_the_owner_records(updated: bool, tmp_path: Path) -> None:
    world = _world()
    team = tmp_path / "team"
    team.mkdir()
    scopes: list[Scope] = []
    vibe = Vibe(owner="o", resources=(_skill(tmp_path, InstallMode.COPY),))
    for name in ("p1", "p2"):
        (tmp_path / name / ".claude").mkdir(parents=True)
        os.symlink(team, tmp_path / name / ".claude" / "skills", target_is_directory=True)
        scopes.append(Scope(kind=ScopeKind.PROJECT, project=tmp_path / name))
        world.apply(world.plan(vibe, selection=("claude",), scope=scopes[-1]))
    if updated:
        text = "---\nname: sk\ndescription: New text.\n---\nUse it.\n"
        (tmp_path / "source" / "sk" / "SKILL.md").write_text(text, encoding="utf-8")
        world.apply(world.plan(vibe, selection=("claude",), scope=scopes[0]))
    world.apply(world.remove_plan("o", selection=("claude",), scope=scopes[0]))
    assert (team / "sk" / "SKILL.md").is_file()
    world.apply(world.plan(vibe, selection=("claude",), scope=scopes[1]))
    world.apply(world.remove_plan("o", selection=("claude",), scope=scopes[1]))
    assert not os.path.lexists(team / "sk")


def test_remove_for_one_agent_keeps_the_skill_of_the_other_agent(tmp_path: Path) -> None:
    world = _world()
    shared, claude = world.home / ".agents" / "skills", world.home / ".claude" / "skills"
    shared.mkdir(parents=True)
    claude.parent.mkdir()
    skill = _skill(tmp_path, InstallMode.COPY)
    world.apply(world.plan(Vibe(owner="o", resources=(replace(skill, hosts=("codex",)),)), selection=HOSTS))
    os.symlink(shared, claude, target_is_directory=True)
    world.apply(world.plan(Vibe(owner="o", resources=(replace(skill, hosts=("claude",)),)), selection=("claude",)))
    world.apply(world.remove_plan("o", selection=("codex",)))
    assert (claude / "sk" / "SKILL.md").is_file()
    world.apply(world.remove_plan("o", selection=HOSTS))
    assert not os.path.lexists(shared / "sk")


@pytest.mark.parametrize("mode", [InstallMode.SYMLINK, InstallMode.COPY])
def test_a_source_that_becomes_a_link_to_the_destination_keeps_the_skill(mode: InstallMode, tmp_path: Path) -> None:
    world = _world()
    placed = world.home / ".claude" / "skills" / "sk"
    placed.parent.mkdir(parents=True)
    skill = _skill(tmp_path, mode)
    world.apply(world.plan(Vibe(owner="o", resources=(skill,)), selection=("claude",)))
    shutil.rmtree(skill.source)
    os.symlink(placed, skill.source, target_is_directory=True)
    world.apply(world.remove_plan("o", selection=("claude",)))
    assert (skill.source / "SKILL.md").is_file()


def test_a_copy_that_changed_with_its_source_can_be_removed(tmp_path: Path) -> None:
    world = _world()
    (world.home / ".claude").mkdir()
    skill = _skill(tmp_path, InstallMode.COPY)
    vibe = Vibe(owner="o", resources=(skill,))
    world.apply(world.plan(vibe, selection=("claude",)))
    placed = world.home / ".claude" / "skills" / "sk"
    for folder in (skill.source, placed):
        (folder / "SKILL.md").write_text("---\nname: sk\ndescription: Pulled.\n---\nUse it.\n", encoding="utf-8")
    plan = world.plan(vibe, selection=("claude",))
    assert _statuses(plan) == [ChangeStatus.ADOPT]
    world.apply(plan)
    assert _statuses(world.plan(vibe, selection=("claude",))) == [ChangeStatus.KEEP]
    world.apply(world.remove_plan("o", selection=("claude",)))
    assert not os.path.lexists(placed)


@pytest.mark.parametrize("take_over", [False, True])
def test_remove_keeps_a_skill_that_another_owner_records_with_older_content(take_over: bool, tmp_path: Path) -> None:
    world = _world()
    skill = _skill(tmp_path, InstallMode.COPY)
    vibes = {owner: Vibe(owner=owner, resources=(skill,)) for owner in ("a", "b")}
    for vibe in vibes.values():
        world.apply(world.plan(vibe, selection=("claude",)))
    placed = world.home / ".claude" / "skills" / "sk" / "SKILL.md"
    text = "---\nname: sk\ndescription: New text.\n---\nUse it.\n"
    (skill.source / "SKILL.md").write_text(text, encoding="utf-8")
    if not take_over:
        placed.write_text(text, encoding="utf-8")
    world.apply(world.plan(vibes["a"], selection=("claude",), take_over={"skill:sk"} if take_over else ()))
    assert placed.read_text(encoding="utf-8") == text
    removal = world.remove_plan("a", selection=("claude",))
    assert [change.edits for change in removal.changes] == [()]
    assert "still recorded by b" in removal.changes[0].notes[0]
    world.apply(removal)
    assert placed.is_file()
