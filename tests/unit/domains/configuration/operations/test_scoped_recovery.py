"""Journals belong to the scope of their apply: one project never blocks another."""

from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import JournalPendingError, Scope, ScopeKind, Skill, Vibe
from setmyvibe.domains.configuration.contracts import Plan
from setmyvibe.domains.configuration.operations import applier
from setmyvibe.domains.configuration.operations.journal import (
    Journal,
    JournalState,
    list_journals,
    load_journal,
    new_operation_id,
    write_journal,
)
from setmyvibe.domains.configuration.operations.recovery import recover_all
from setmyvibe.shared.engine.hosts.claude import CLAUDE
from setmyvibe.shared.engine.hosts.codex import CODEX
from tests.fakes.probe import FakeProbe
from tests.fakes.world import World

HOSTS = ("claude", "codex")


def _world() -> World:
    return World([CLAUDE, CODEX], probe=FakeProbe(executables=set()))


def _project(tmp_path: Path, name: str) -> tuple[Scope, Vibe]:
    project = tmp_path / name
    skills = []
    for skill_id in ("one", "two"):
        folder = project / "src-skills" / skill_id
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text(f"---\nname: {skill_id}\ndescription: The {skill_id} skill.\n---\n")
        skills.append(Skill(id=skill_id, source=folder))
    return Scope(kind=ScopeKind.PROJECT, project=project), Vibe(owner="docsdoc", resources=tuple(skills))


def _journals(world: World) -> list[Journal]:
    """The journals on disk. Recovery would change them, so the tests read them."""
    return [load_journal(world.paths, op_id) for op_id in list_journals(world.paths)]


def _interrupt(world: World, plan: Plan, monkeypatch: pytest.MonkeyPatch, at: str) -> None:
    """End the apply at a checkpoint as a killed process would: nothing rolls back, the journal stays."""

    def stop(name: str, env: object) -> None:
        del env
        if name == at:
            raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(applier, "checkpoint", stop)
        with pytest.raises(KeyboardInterrupt):
            world.apply(plan)


def _interrupted_apply(world: World, scope: Scope, vibe: Vibe, monkeypatch: pytest.MonkeyPatch) -> None:
    _interrupt(world, world.plan(vibe, selection=HOSTS, scope=scope), monkeypatch, "commit-1-after")


def _project_files(scope: Scope) -> dict[str, bytes]:
    assert scope.project is not None
    root = scope.project
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def test_an_interrupted_project_apply_is_recovered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world()
    scope, vibe = _project(tmp_path, "a")
    before = _project_files(scope)
    _interrupted_apply(world, scope, vibe, monkeypatch)
    assert _project_files(scope) != before
    (journal,) = _journals(world)
    assert journal.scope == scope.key() and journal.state is JournalState.COMMITTING
    report = recover_all(env=world.env, services=world.services)
    assert [action for _op, action in report.recovered] == ["rolled-back"]
    assert _project_files(scope) == before
    assert _journals(world) == []


def _stuck(world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Scope:
    """Leave a journal of project a that cannot roll back: a committed file changed after the interruption."""
    scope, vibe = _project(tmp_path, "a")
    _interrupted_apply(world, scope, vibe, monkeypatch)
    assert scope.project is not None
    placed = next(p for p in (scope.project / ".claude" / "skills").rglob("SKILL.md"))
    placed.write_text("changed by hand\n")
    return scope


def test_a_stuck_journal_does_not_block_another_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world()
    stuck = _stuck(world, tmp_path, monkeypatch)
    other, vibe = _project(tmp_path, "b")
    world.apply(world.plan(vibe, selection=HOSTS, scope=other))
    assert other.project is not None
    assert (other.project / ".claude" / "skills" / "one" / "SKILL.md").exists()
    assert [j.scope for j in _journals(world)] == [stuck.key()]
    assert {r.scope for r in world.ledger().records} == {other.key()}


def test_a_stuck_journal_blocks_its_own_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world()
    stuck = _stuck(world, tmp_path, monkeypatch)
    with pytest.raises(JournalPendingError, match="cannot be recovered"):
        world.apply(world.plan(Vibe(owner="someone", resources=()), selection=HOSTS, scope=stuck))


def test_recover_reports_what_stays(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world()
    stuck = _stuck(world, tmp_path, monkeypatch)
    with pytest.raises(JournalPendingError):
        recover_all(env=world.env, services=world.services)
    report = recover_all(env=world.env, services=world.services, blocking="none")
    assert report.recovered == () and [j.scope for j in report.pending] == [stuck.key()]


def test_a_journal_without_a_scope_blocks_every_scope(tmp_path: Path) -> None:
    world = _world()
    world.paths.ensure(world.services)
    op = new_operation_id()
    journal = Journal(
        operation_id=op, created_at="t", state=JournalState.VERIFIED, mutations=(), ledger_after={}, host_roots=()
    )
    write_journal(world.paths, journal, world.services)
    with pytest.raises(JournalPendingError):
        recover_all(env=world.env, services=world.services, blocking="project:/elsewhere")
    assert [j.scope for j in _journals(world)] == [""]


def test_roll_forward_changes_only_the_scope_of_the_journal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world()
    first, first_vibe = _project(tmp_path, "a")
    _interrupt(world, world.plan(first_vibe, selection=HOSTS, scope=first), monkeypatch, "verified")
    second, second_vibe = _project(tmp_path, "b")
    journal = world.paths.journal
    parked = tmp_path / "parked"
    journal.rename(parked)
    world.apply(world.plan(second_vibe, selection=HOSTS, scope=second))
    journal.rmdir()  # Windows does not rename a folder over another one, also when that one is empty.
    parked.rename(journal)
    assert {r.scope for r in world.ledger().records} == {second.key()}
    recover_all(env=world.env, services=world.services)
    assert {r.scope for r in world.ledger().records} == {first.key(), second.key()}
