"""Skills at project scope: a committed canonical source in a folder that agents read, copies, and markers."""

from __future__ import annotations

import json
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from setmyvibe.contracts import InstallMode, Scope, ScopeKind, Skill, Vibe
from setmyvibe.domains.configuration.contracts import ChangeStatus, Plan
from setmyvibe.domains.configuration.engine.markers import MARKER_NAME
from setmyvibe.shared.engine.hosts.base import Host
from setmyvibe.shared.engine.hosts.claude import CLAUDE
from setmyvibe.shared.engine.hosts.codex import CODEX
from setmyvibe.shared.engine.hosts.opencode import OPENCODE
from setmyvibe.shared.engine.hosts.registry import BUILTIN_HOSTS
from tests.fakes.probe import FakeProbe
from tests.fakes.world import World

HOSTS = ("claude", "codex", "opencode")
NEUTRAL = "---\nname: {id}\ndescription: The {id} skill.\n---\nUse it.\n"


def _world() -> World:
    return World([CLAUDE, CODEX, OPENCODE], probe=FakeProbe(executables=set()))


def _source(project: Path, skill_id: str) -> Skill:
    folder = project / ".agents" / "skills" / skill_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(NEUTRAL.format(id=skill_id))
    return Skill(id=skill_id, source=folder)


def _scope(project: Path) -> Scope:
    return Scope(kind=ScopeKind.PROJECT, project=project)


def _files(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def _plan(world: World, project: Path, *skills: Skill) -> Plan:
    return world.plan(Vibe(owner="docsdoc", resources=skills), selection=HOSTS, scope=_scope(project))


def _apply(world: World, project: Path, *skills: Skill) -> Plan:
    plan = _plan(world, project, *skills)
    world.apply(plan)
    return plan


def _by_path(plan: Plan) -> dict[Path, ChangeStatus]:
    return {c.location.path: c.status for c in plan.changes}


def test_project_apply_writes_only_the_claude_copy(tmp_path: Path) -> None:
    world, project = _world(), tmp_path / "proj"
    skill = _source(project, "doc")
    before = _files(project / ".agents")
    plan = _apply(world, project, skill)
    source_change = next(c for c in plan.changes if c.location.path == skill.source)
    assert source_change.status is ChangeStatus.KEEP and not source_change.edits
    assert "the destination is the source" in source_change.notes
    copy = project / ".claude" / "skills" / "doc"
    assert _by_path(plan)[copy] is ChangeStatus.CREATE
    assert _files(project / ".agents") == before
    assert sorted(p.relative_to(project).as_posix() for p in project.rglob("*") if p.is_file()) == [
        ".agents/skills/doc/SKILL.md",
        f".claude/skills/doc/{MARKER_NAME}",
        ".claude/skills/doc/SKILL.md",
    ]
    assert (copy / "SKILL.md").read_bytes() == (skill.source / "SKILL.md").read_bytes()
    assert not copy.is_symlink()
    assert all(record.path != skill.source for record in world.ledger().records)
    assert not world.env.skill_store_dir().exists()


def test_marker_names_the_owner_and_the_content_without_a_path(tmp_path: Path) -> None:
    world, project = _world(), tmp_path / "proj"
    _apply(world, project, _source(project, "doc"))
    marker = json.loads((project / ".claude" / "skills" / "doc" / MARKER_NAME).read_text())
    assert marker["owner"] == "docsdoc" and marker["skill"] == "doc" and set(marker) == {"owner", "skill", "files"}
    assert str(tmp_path) not in json.dumps(marker)


def test_second_apply_keeps_everything(tmp_path: Path) -> None:
    world, project = _world(), tmp_path / "proj"
    skill = _source(project, "doc")
    _apply(world, project, skill)
    assert {c.status for c in _plan(world, project, skill).changes} == {ChangeStatus.KEEP}


@pytest.mark.needs_links
def test_copy_is_the_project_default_and_symlink_stays_available(tmp_path: Path) -> None:
    world, project = _world(), tmp_path / "proj"
    skill = _source(project, "doc")
    copy = project / ".claude" / "skills" / "doc"
    change = next(c for c in _plan(world, project, skill).changes if c.location.path == copy)
    assert isinstance(change.after, dict) and change.after["mode"] == "copy"
    linked = Skill(id="doc", source=skill.source, install_mode=InstallMode.SYMLINK)
    change = next(c for c in _plan(world, project, linked).changes if c.location.path == copy)
    assert isinstance(change.after, dict) and change.after["mode"] == "symlink"


def test_remove_never_deletes_the_source(tmp_path: Path) -> None:
    world, project = _world(), tmp_path / "proj"
    skill = _source(project, "doc")
    _apply(world, project, skill)
    world.apply(world.remove_plan("docsdoc", selection=HOSTS, scope=_scope(project)))
    assert (skill.source / "SKILL.md").exists()
    assert not (project / ".claude" / "skills" / "doc").exists()


def test_a_skill_dropped_from_the_vibe_never_deletes_its_source(tmp_path: Path) -> None:
    world, project = _world(), tmp_path / "proj"
    doc, other = _source(project, "doc"), _source(project, "other")
    _apply(world, project, doc, other)
    _apply(world, project, other)
    assert (doc.source / "SKILL.md").exists()
    assert not (project / ".claude" / "skills" / "doc").exists()


def test_fresh_clone_prunes_owned_copies_and_keeps_foreign_folders(tmp_path: Path) -> None:
    world, project = _world(), tmp_path / "proj"
    doc, other = _source(project, "doc"), _source(project, "other")
    _apply(world, project, doc, other)
    claude_skills = project / ".claude" / "skills"
    foreign = claude_skills / "foreign"
    foreign.mkdir()
    (foreign / "SKILL.md").write_text(NEUTRAL.format(id="foreign"))
    stranger = claude_skills / "stranger"
    shutil.copytree(claude_skills / "doc", stranger)
    marker = json.loads((stranger / MARKER_NAME).read_text())
    (stranger / MARKER_NAME).write_text(json.dumps({**marker, "owner": "someone-else"}))
    world.paths.ledger.unlink()
    shutil.rmtree(doc.source)
    plan = _plan(world, project, other)
    assert _by_path(plan)[claude_skills / "doc"] is ChangeStatus.REMOVE
    assert claude_skills / "foreign" not in _by_path(plan) and stranger not in _by_path(plan)
    world.apply(plan)
    assert not (claude_skills / "doc").exists()
    assert (foreign / "SKILL.md").exists() and (stranger / "SKILL.md").exists()
    assert (claude_skills / "other" / "SKILL.md").exists()


def test_a_changed_owned_copy_is_a_conflict_not_a_removal(tmp_path: Path) -> None:
    world, project = _world(), tmp_path / "proj"
    doc, other = _source(project, "doc"), _source(project, "other")
    _apply(world, project, doc, other)
    copy = project / ".claude" / "skills" / "doc"
    (copy / "SKILL.md").write_text("edited by hand\n")
    world.paths.ledger.unlink()
    plan = _plan(world, project, other)
    change = next(c for c in plan.changes if c.location.path == copy)
    assert change.status is ChangeStatus.CONFLICT and change.reason == "changed outside SetMyVibe"


def test_remove_without_a_ledger_removes_the_owned_copies(tmp_path: Path) -> None:
    world, project = _world(), tmp_path / "proj"
    skill = _source(project, "doc")
    _apply(world, project, skill)
    world.paths.ledger.unlink()
    world.apply(world.remove_plan("docsdoc", selection=HOSTS, scope=_scope(project)))
    assert not (project / ".claude" / "skills" / "doc").exists()
    assert (skill.source / "SKILL.md").exists()


def test_moved_checkout_adopts_its_copies(tmp_path: Path) -> None:
    world, project = _world(), tmp_path / "proj"
    _apply(world, project, _source(project, "doc"))
    moved = tmp_path / "moved"
    project.rename(moved)
    skill = Skill(id="doc", source=moved / ".agents" / "skills" / "doc")
    plan = _apply(world, moved, skill)
    assert _by_path(plan)[moved / ".claude" / "skills" / "doc"] is ChangeStatus.ADOPT
    assert {c.status for c in _plan(world, moved, skill).changes} == {ChangeStatus.KEEP}
    world.apply(world.remove_plan("docsdoc", selection=HOSTS, scope=_scope(moved)))
    assert not (moved / ".claude" / "skills" / "doc").exists()


def test_an_explicit_host_that_is_not_installed_is_written(tmp_path: Path) -> None:
    world, project = _world(), tmp_path / "proj"
    skill = _source(project, "doc")
    plan = world.plan(Vibe(owner="docsdoc", resources=(skill,)), selection=("claude",), scope=_scope(project))
    world.apply(plan)
    assert (project / ".claude" / "skills" / "doc" / "SKILL.md").exists()


def test_a_converted_copy_is_kept_on_the_next_plan(tmp_path: Path) -> None:
    world, project = _world(), tmp_path / "proj"
    folder = project / ".agents" / "skills" / "manual"
    folder.mkdir(parents=True)
    text = "---\nname: manual\ndescription: Manual skill.\ndisable-model-invocation: true\n---\nUse it.\n"
    (folder / "SKILL.md").write_text(text)
    skill = Skill(id="manual", source=folder)
    plan = _apply(world, project, skill)
    assert any(c.notes for c in plan.changes)
    assert {c.status for c in _plan(world, project, skill).changes} <= {ChangeStatus.KEEP, ChangeStatus.BLOCKED}


def test_a_manual_only_skill_is_copied_for_codex(tmp_path: Path) -> None:
    world, project = _world(), tmp_path / "proj"
    folder = tmp_path / "source" / "manual"
    folder.mkdir(parents=True)
    text = "---\nname: manual\ndescription: Manual skill.\ndisable-model-invocation: true\n---\nUse it.\n"
    (folder / "SKILL.md").write_text(text)
    _apply(world, project, Skill(id="manual", source=folder))
    assert {"SKILL.md", "agents/openai.yaml", MARKER_NAME} <= set(_files(project / ".agents" / "skills" / "manual"))


def _claim_source(world: World, skill: Skill, project: Path) -> None:
    """An older setmyvibe adopted the source folder as an owned copy: put that record in the ledger."""
    ledger = world.ledger()
    copy = next(r for r in ledger.records if r.path == project / ".claude" / "skills" / skill.id)
    claimed = replace(copy, path=skill.source, hints={**copy.hints, "source": skill.source.as_posix()})
    ledger.with_changes(add=[claimed]).save(world.paths, world.services)


def test_an_old_record_of_the_source_is_dropped_by_apply(tmp_path: Path) -> None:
    world, project = _world(), tmp_path / "proj"
    skill = _source(project, "doc")
    _apply(world, project, skill)
    _claim_source(world, skill, project)
    _apply(world, project, skill)
    assert all(record.path != skill.source for record in world.ledger().records)
    assert (skill.source / "SKILL.md").exists()


def test_remove_drops_an_old_record_of_the_source_and_keeps_the_folder(tmp_path: Path) -> None:
    world, project = _world(), tmp_path / "proj"
    skill = _source(project, "doc")
    _apply(world, project, skill)
    _claim_source(world, skill, project)
    plan = world.remove_plan("docsdoc", selection=HOSTS, scope=_scope(project))
    source_change = next(c for c in plan.changes if c.location.path == skill.source)
    assert not source_change.edits and source_change.notes == (
        "the destination is the source: only the record is dropped",
    )
    world.apply(plan)
    assert (skill.source / "SKILL.md").exists()
    assert world.ledger().for_owner("docsdoc") == ()


@pytest.mark.needs_links
def test_a_link_to_the_source_is_not_the_source(tmp_path: Path) -> None:
    world, project = _world(), tmp_path / "proj"
    skill = _source(project, "doc")
    copy = project / ".claude" / "skills" / "doc"
    copy.parent.mkdir(parents=True)
    copy.symlink_to(skill.source, target_is_directory=True)
    change = next(c for c in _plan(world, project, skill).changes if c.location.path == copy)
    assert not change.unowned and change.status is not ChangeStatus.KEEP


@pytest.mark.needs_links
def test_a_source_reached_through_a_linked_parent_is_the_source(tmp_path: Path) -> None:
    world, real = _world(), tmp_path / "real"
    skill = _source(real, "doc")
    project = tmp_path / "proj"
    project.symlink_to(real, target_is_directory=True)
    linked = Skill(id="doc", source=project / ".agents" / "skills" / "doc")
    change = next(c for c in _plan(world, real, linked).changes if c.location.path == skill.source)
    assert change.unowned and change.status is ChangeStatus.KEEP


@pytest.mark.parametrize("host", BUILTIN_HOSTS, ids=lambda h: h.id)
def test_no_host_writes_or_owns_the_declared_source(host: Host, tmp_path: Path) -> None:
    world, project = World([host], probe=FakeProbe(executables=set())), tmp_path / "proj"
    skill = _source(project, "doc")
    before = _files(project / ".agents")
    plan = world.plan(Vibe(owner="docsdoc", resources=(skill,)), selection=(host.id,), scope=_scope(project))
    for change in plan.changes:
        if change.location.path == skill.source:
            assert change.unowned and change.status is ChangeStatus.KEEP and not change.edits
    world.apply(plan)
    assert _files(project / ".agents") == before
    assert all(record.path != skill.source for record in world.ledger().records)
    world.apply(world.remove_plan("docsdoc", selection=(host.id,), scope=_scope(project)))
    assert _files(project / ".agents") == before
