from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

from setmyvibe.contracts import (
    Artifact,
    FilesystemPort,
    Hook,
    HookEvent,
    InstallMode,
    Instructions,
    LegacyEntry,
    McpServer,
    Operation,
    Scope,
    ScopeKind,
    Setting,
    Skill,
    Strategy,
    TreeSpec,
    Vibe,
)
from setmyvibe.domains.configuration.contracts import Change, ChangeStatus, Plan
from setmyvibe.shared.engine.hashing import content_hash
from setmyvibe.shared.engine.hosts import claude, codex
from setmyvibe.shared.engine.hosts.base import Host
from setmyvibe.shared.engine.hosts.handlers.mcp_file import McpInFile
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders
from setmyvibe.shared.engine.skill_syntax import STANDARD_SYNTAX, SkillSyntax
from tests.fakes.host import FAKE, FAKE_TOML
from tests.fakes.probe import FakeProbe
from tests.fakes.services import NoSymlinkFilesystem
from tests.fakes.world import World

SERVER = McpServer(name="s", command="srv", args=("a",))


def _statuses(plan: Plan) -> list[str]:
    return [c.status.value for c in plan.changes]


def _skill(tmp_path: Path, name: str = "sk") -> Skill:
    folder = tmp_path / "skills-src" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Test skill {name}.\n---\n")
    return Skill(id=name, source=folder)


def test_status_create(tmp_path: Path) -> None:
    world = World([FAKE])
    plan = world.plan(Vibe(owner="o", resources=(SERVER,)))
    assert _statuses(plan) == ["create"]
    change = plan.changes[0]
    assert change.after == {"command": "srv", "args": ["a"]}
    assert change.shell_command == "srv a"
    assert change.edits[0].operation is Operation.SET
    assert plan.next_steps == ("Restart fake.",)


def test_status_keep_and_adopt(tmp_path: Path) -> None:
    world = World([FAKE])
    vibe = Vibe(owner="o", resources=(SERVER,))
    world.apply(world.plan(vibe))
    assert _statuses(world.plan(vibe)) == ["keep"]
    other = Vibe(owner="p", resources=(SERVER,))
    assert _statuses(world.plan(other)) == ["adopt"]


def test_status_update_when_record_matches(tmp_path: Path) -> None:
    world = World([FAKE])
    world.apply(world.plan(Vibe(owner="o", resources=(SERVER,))))
    changed = replace(SERVER, args=("b",))
    plan = world.plan(Vibe(owner="o", resources=(changed,)))
    assert _statuses(plan) == ["update"]


def test_status_conflict_changed_outside(tmp_path: Path) -> None:
    world = World([FAKE])
    world.apply(world.plan(Vibe(owner="o", resources=(SERVER,))))
    config = world.home / ".fake" / "config.jsonc"
    config.write_text(config.read_text().replace('"a"', '"zzz"'))
    plan = world.plan(Vibe(owner="o", resources=(replace(SERVER, args=("b",)),)))
    assert _statuses(plan) == ["conflict"] and plan.changes[0].reason == "changed outside SetMyVibe"
    taken = world.plan(Vibe(owner="o", resources=(replace(SERVER, args=("b",)),)), take_over={"mcp:s"})
    assert _statuses(taken) == ["conflict"] and taken.changes[0].edits and len(taken.writes) == 1


def test_status_conflict_existing_entry(tmp_path: Path) -> None:
    world = World([FAKE])
    config = world.home / ".fake" / "config.jsonc"
    config.parent.mkdir(parents=True)
    config.write_text('{"servers": {"s": {"command": "theirs"}}}\n')
    plan = world.plan(Vibe(owner="o", resources=(SERVER,)))
    assert _statuses(plan) == ["conflict"]
    assert plan.changes[0].reason == "an entry with this name already exists"
    taken = world.plan(Vibe(owner="o", resources=(SERVER,)), take_over={"mcp:s"})
    assert taken.changes[0].edits


def test_status_remove_variants(tmp_path: Path) -> None:
    world = World([FAKE])
    world.apply(world.plan(Vibe(owner="o", resources=(SERVER,))))
    plan = world.plan(Vibe(owner="o", resources=()))
    assert _statuses(plan) == ["remove"] and plan.changes[0].edits
    config = world.home / ".fake" / "config.jsonc"
    config.write_text('{"other": 1}\n')
    absent = world.plan(Vibe(owner="o", resources=()))
    assert (
        _statuses(absent) == ["remove"]
        and absent.changes[0].notes == ("already absent",)
        and not absent.changes[0].edits
    )
    config.write_text('{"servers": {"s": {"command": "edited"}}}\n')
    conflict = world.plan(Vibe(owner="o", resources=()))
    assert _statuses(conflict) == ["conflict"] and not conflict.changes[0].edits


def test_list_item_update(tmp_path: Path) -> None:
    world = World([FAKE])
    world.apply(world.plan(Vibe(owner="o", resources=(Setting(key="fake.tags", value=["a", "b"]),))))
    plan = world.plan(Vibe(owner="o", resources=(Setting(key="fake.tags", value=["a", "c"]),)))
    assert _statuses(plan) == ["keep", "update"]
    ops = [e.operation for e in plan.changes[1].edits]
    assert ops == [Operation.LIST_REMOVE, Operation.LIST_ADD]


def test_other_owner_conflict(tmp_path: Path) -> None:
    world = World([FAKE])
    world.apply(world.plan(Vibe(owner="o", resources=(SERVER,))))
    plan = world.plan(Vibe(owner="p", resources=(replace(SERVER, args=("different",)),)))
    assert _statuses(plan) == ["conflict"] and plan.changes[0].reason == "owned by o"


def test_other_owner_equal_value_adopts_and_remove_keeps_location(tmp_path: Path) -> None:
    world = World([FAKE])
    world.apply(world.plan(Vibe(owner="o", resources=(SERVER,))))
    world.apply(world.plan(Vibe(owner="p", resources=(SERVER,))))
    assert len(world.ledger().records) == 2
    plan = world.plan(Vibe(owner="o", resources=()))
    assert _statuses(plan) == ["remove"] and not plan.changes[0].edits
    assert "still recorded by p" in plan.changes[0].notes[0]


def test_shared_location_merges_hosts(tmp_path: Path) -> None:
    world = World([FAKE, FAKE_TOML])
    project = Scope(kind=ScopeKind.PROJECT, project=tmp_path / "proj")
    plan = world.plan(Vibe(owner="o", resources=(Instructions(id="i", content="x"),)), scope=project)
    assert len(plan.changes) == 1 and plan.changes[0].host_ids == ("fake", "faketoml")


def test_shared_location_conflict_blocks_later_host(tmp_path: Path) -> None:
    other = replace(
        FAKE,
        id="other",
        mcp=McpInFile(
            lambda ctx: ctx.env.home / ".fake" / "config.jsonc",
            lambda name: ("servers", name),
            lambda server, ctx: ({"command": "different"}, ()),
            lambda name, raw: None,
            re.compile(r".+"),
            ("servers",),
        ),
    )
    world = World([FAKE, other])
    plan = world.plan(Vibe(owner="o", resources=(SERVER,)))
    assert _statuses(plan) == ["create", "blocked"]
    assert plan.blocked[0].host_ids == ("other",)
    assert plan.blocked[0].reason == f"conflicts with fake at {tmp_path / 'home' / '.fake' / 'config.jsonc'}"


def test_skill_dedupe_by_reads(tmp_path: Path) -> None:
    fake_reads_other = replace(
        FAKE,
        id="writer",
        write_roots=lambda ctx: (ctx.env.home,),
        skills=SkillFolders(
            lambda ctx: ctx.env.home / ".writer-skills", lambda ctx: (ctx.env.home / ".writer-skills",)
        ),
    )
    reader = replace(
        FAKE_TOML,
        id="reader",
        write_roots=lambda ctx: (ctx.env.home,),
        skills=SkillFolders(
            lambda ctx: ctx.env.home / ".reader-skills",
            lambda ctx: (ctx.env.home / ".reader-skills", ctx.env.home / ".writer-skills"),
        ),
    )
    world = World([fake_reads_other, reader])
    plan = world.plan(Vibe(owner="o", resources=(_skill(tmp_path),)))
    assert len(plan.changes) == 1
    assert plan.changes[0].host_ids == ("writer", "reader")
    assert plan.changes[0].location.path == tmp_path / "home" / ".writer-skills" / "sk"


def test_take_over_turns_conflict_into_update(tmp_path: Path) -> None:
    world = World([FAKE])
    config = world.home / ".fake" / "config.jsonc"
    config.parent.mkdir(parents=True)
    config.write_text('{"servers": {"s": {"command": "theirs"}}}\n')
    vibe = Vibe(owner="o", resources=(SERVER,))
    plan = world.plan(vibe, take_over={"mcp:s"})
    assert plan.take_over == frozenset({"mcp:s"}) and len(plan.writes) == 1
    world.apply(plan)
    assert '"srv"' in config.read_text() and "theirs" not in config.read_text()
    assert _statuses(world.plan(vibe)) == ["keep"]


def test_legacy_list_item_and_value(tmp_path: Path) -> None:
    world = World([FAKE])
    config = world.home / ".fake" / "config.jsonc"
    config.parent.mkdir(parents=True)
    config.write_text('{"plugin": [{"name": "old-plugin"}, {"name": "keep-plugin"}], "legacy": {"x": 1}}\n')
    vibe = Vibe(
        owner="o",
        resources=(),
        legacy=(
            LegacyEntry(host="fake", file="config", selector=("plugin",), match={"name": "old-plugin"}),
            LegacyEntry(host="fake", file="config", selector=("legacy",), match={"x": 1}),
        ),
    )
    plan = world.plan(vibe)
    assert [(c.status.value, c.legacy, c.edits[0].operation.value) for c in plan.changes] == [
        ("remove", True, "list-remove"),
        ("remove", True, "delete"),
    ]
    world.apply(plan)
    assert config.read_text() == '{"plugin": [{"name": "keep-plugin"}]}\n'
    assert world.ledger().records == ()


def test_blocked_unsupported_and_variant(tmp_path: Path) -> None:
    world = World([FAKE, FAKE_TOML])
    hook = Hook(id="h", event=HookEvent.STOP, command=("x",))
    plan = world.plan(Vibe(owner="o", resources=(hook,)))
    assert _statuses(plan) == ["create", "blocked"]
    assert plan.blocked[0].reason == "FakeToml hooks need a plugin artifact"
    local = Scope(kind=ScopeKind.PROJECT, project=tmp_path / "p", variant="local")
    variant_plan = world.plan(Vibe(owner="o", resources=(SERVER,)), scope=local)
    assert {c.reason for c in variant_plan.changes} == {"Fake has no local scope", "FakeToml has no local scope"}


def test_path_escape_blocked(tmp_path: Path) -> None:
    escaping = replace(FAKE, write_roots=lambda ctx: (ctx.root / "nowhere",))
    world = World([escaping])
    plan = world.plan(Vibe(owner="o", resources=(SERVER,)))
    assert _statuses(plan) == ["blocked"] and "outside the allowed folders" in (plan.changes[0].reason or "")


def test_missing_skill_md_blocked(tmp_path: Path) -> None:
    world = World([FAKE])
    empty = tmp_path / "empty"
    empty.mkdir()
    plan = world.plan(Vibe(owner="o", resources=(Skill(id="s", source=empty),)))
    assert plan.changes[0].reason == f"{empty} has no SKILL.md"


def test_unparsable_file_blocked(tmp_path: Path) -> None:
    world = World([FAKE])
    config = world.home / ".fake" / "config.jsonc"
    config.parent.mkdir(parents=True)
    config.write_text("{ not json")
    plan = world.plan(Vibe(owner="o", resources=(SERVER,)))
    assert _statuses(plan) == ["blocked"] and "does not parse" in (plan.changes[0].reason or "")


def test_copy_fallback_note(tmp_path: Path) -> None:
    world = World([FAKE], files=NoSymlinkFilesystem())
    plan = world.plan(Vibe(owner="o", resources=(_skill(tmp_path),)))
    change = plan.changes[0]
    assert "copy (symbolic links are not available)" in change.notes
    assert change.after == {"source": (tmp_path / "skills-src" / "sk").as_posix(), "mode": "copy", "store": None}
    assert change.hints["store"] == ""


def test_a_skill_lives_as_a_copy_where_links_are_not_available(tmp_path: Path) -> None:
    world = World([FAKE], files=NoSymlinkFilesystem())
    skill = _skill(tmp_path)
    vibe = Vibe(owner="o", resources=(skill,))
    dest = world.home / ".shared-skills" / "sk"
    world.apply(world.plan(vibe))
    assert dest.is_dir() and not dest.is_symlink()
    assert _statuses(world.plan(vibe)) == ["keep"]
    text = "---\nname: sk\ndescription: Changed.\n---\n"
    (skill.source / "SKILL.md").write_text(text)
    plan = world.plan(vibe)
    assert _statuses(plan) == ["update"]
    world.apply(plan)
    assert not dest.is_symlink() and (dest / "SKILL.md").read_text() == text
    world.apply(world.remove_plan("o"))
    assert not dest.exists() and skill.source.is_dir()
    assert not world.env.skill_store_dir().exists()


def _refusing_symlinks(host: Host) -> Host:
    assert isinstance(host.skills, SkillFolders)
    skills = SkillFolders(host.skills.write_root, host.skills.read_roots, allows_symlinks=False)
    return replace(host, skills=skills)


def test_host_disallowing_symlinks_forces_copy(tmp_path: Path) -> None:
    host = _refusing_symlinks(FAKE)
    world = World([host])
    plan = world.plan(Vibe(owner="o", resources=(_skill(tmp_path),)))
    change = plan.changes[0]
    assert "copy (Fake cannot read symlinked skills)" in change.notes
    assert change.hints["mode"] == "copy" and change.hints["store"] == ""
    world.apply(plan)
    dest = world.home / ".shared-skills" / "sk"
    assert dest.is_dir() and not dest.is_symlink() and (dest / "SKILL.md").is_file()
    assert _statuses(world.plan(Vibe(owner="o", resources=(_skill(tmp_path),)))) == ["keep"]


@pytest.mark.needs_links
def test_shared_folder_forces_copy_when_a_configurable_reader_disallows_symlinks(tmp_path: Path) -> None:
    hosts = [FAKE, _refusing_symlinks(FAKE_TOML)]
    vibe = Vibe(owner="o", resources=(_skill(tmp_path),))
    world = World(hosts)
    plain = world.plan(vibe, selection=["fake"])
    assert plain.changes[0].after["mode"] == "symlink"  # type: ignore[index]
    (world.home / ".faketoml").mkdir(parents=True)
    filtered = world.plan(vibe, selection=["fake"])
    full = world.plan(vibe, selection="all")
    for plan in (filtered, full):
        (change,) = plan.changes
        assert change.after["mode"] == "copy"  # type: ignore[index]
        assert change.host_ids == ("fake", "faketoml")
    assert filtered.changes[0].desired_hash == full.changes[0].desired_hash


@pytest.mark.needs_links
def test_existing_symlink_migrates_to_copy_with_update(tmp_path: Path) -> None:
    hosts = [FAKE, _refusing_symlinks(FAKE_TOML)]
    vibe = Vibe(owner="o", resources=(_skill(tmp_path),))
    world = World(hosts)
    world.apply(world.plan(vibe, selection=["fake"]))
    dest = world.home / ".shared-skills" / "sk"
    store = world.env.skill_store_entry("o", "sk", dest)
    assert dest.is_symlink() and store.exists()
    (world.home / ".faketoml").mkdir(parents=True)
    plan = world.plan(vibe, selection=["fake"])
    assert _statuses(plan) == ["update"]
    world.apply(plan)
    assert dest.is_dir() and not dest.is_symlink() and (dest / "SKILL.md").is_file()
    assert not store.exists()
    assert _statuses(world.plan(vibe, selection=["fake"])) == ["keep"]


def test_plan_writes_nothing(tmp_path: Path) -> None:
    world = World([FAKE, FAKE_TOML])
    before = world.snapshot()
    world.plan(Vibe(owner="o", resources=(SERVER, _skill(tmp_path), Instructions(id="i", content="x"))))
    assert world.snapshot() == before
    assert not world.paths.root.exists()


def test_plan_creates_no_folders(tmp_path: Path) -> None:
    world = World([FAKE, FAKE_TOML])
    before = world.snapshot(folders=True)
    world.plan(Vibe(owner="o", resources=(_skill(tmp_path),)))
    assert not (world.home / ".shared-skills").exists()
    assert world.snapshot(folders=True) == before


def test_next_steps_only_for_hosts_with_writes(tmp_path: Path) -> None:
    world = World([FAKE, FAKE_TOML])
    server = McpServer(name="s", command="x", hosts=("faketoml",))
    plan = world.plan(Vibe(owner="o", resources=(server,)))
    assert plan.next_steps == ("Restart faketoml.",)


def test_probe_selection_installed(tmp_path: Path) -> None:
    world = World([FAKE, FAKE_TOML], probe=FakeProbe(executables=set()))
    plan = world.plan(Vibe(owner="o", resources=(SERVER,)), selection="installed")
    assert plan.changes == () and plan.host_ids == ()


def test_artifact_hook_pair(tmp_path: Path) -> None:
    world = World([FAKE])
    hook = Hook(
        id="h",
        event=HookEvent.STOP,
        command=("python", "{artifact}"),
        artifacts={"*": Artifact(filename="x.py", content=b"print(1)\n")},
    )
    plan = world.plan(Vibe(owner="o", resources=(hook,)))
    assert _statuses(plan) == ["create", "create"]
    assert plan.changes[0].location.strategy is Strategy.FILE


def test_blocked_resource_keeps_its_record(tmp_path: Path) -> None:
    world = World([FAKE])
    skill = _skill(tmp_path)
    vibe = Vibe(owner="o", resources=(skill,))
    world.apply(world.plan(vibe))
    (skill.source / "SKILL.md").unlink()
    before = world.snapshot()
    plan = world.plan(vibe)
    assert [(c.status.value, c.resource_id) for c in plan.changes] == [("blocked", "skill:sk")]
    world.apply(plan)
    assert world.snapshot() == before
    assert [r.resource_id for r in world.ledger().for_owner("o")] == ["skill:sk"]


def _store(world: World) -> Path:
    return world.env.skill_store_entry("o", "sk", world.home / ".shared-skills" / "sk")


def test_skill_keep_on_unchanged_content(tmp_path: Path) -> None:
    world = World([FAKE])
    vibe = Vibe(owner="o", resources=(_skill(tmp_path),))
    world.apply(world.plan(vibe))
    assert _statuses(world.plan(vibe)) == ["keep"]


@pytest.mark.needs_links
def test_skill_update_on_changed_content(tmp_path: Path) -> None:
    world = World([FAKE])
    skill = _skill(tmp_path)
    vibe = Vibe(owner="o", resources=(skill,))
    world.apply(world.plan(vibe))
    (skill.source / "SKILL.md").write_text("---\nname: sk\ndescription: Changed.\n---\n")
    (change,) = world.plan(vibe).changes
    assert change.status.value == "update"
    assert [e.operation for e in change.edits] == [Operation.REMOVE_TREE, Operation.PLACE_TREE]
    assert change.edits[0].hints["store"] == _store(world).as_posix()
    placed = change.edits[1].value
    assert isinstance(placed, TreeSpec) and placed.store == _store(world)


def _direct_link(world: World, skill: Skill) -> Path:
    dest = world.home / ".shared-skills" / "sk"
    if dest.is_symlink():
        dest.unlink()
    dest.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(skill.source, dest, target_is_directory=True)
    return dest


@pytest.mark.needs_links
def test_own_direct_link_migrates_with_update(tmp_path: Path) -> None:
    world = World([FAKE])
    skill = _skill(tmp_path)
    vibe = Vibe(owner="o", resources=(skill,))
    world.apply(world.plan(vibe))
    _direct_link(world, skill)
    ledger = world.ledger()
    (record,) = ledger.records
    hints = {k: v for k, v in record.hints.items() if k != "store"}
    old = replace(
        record,
        content_hash=content_hash("link:" + skill.source.as_posix()),
        hints={**hints, "mode": "symlink", "target": skill.source.as_posix()},
    )
    ledger.with_changes(add=[old]).save(world.paths, world.services)
    plan = world.plan(vibe)
    assert _statuses(plan) == ["update"]
    assert not plan.take_over


@pytest.mark.needs_links
def test_unowned_direct_link_migrates_with_update(tmp_path: Path) -> None:
    world = World([FAKE])
    skill = _skill(tmp_path)
    _direct_link(world, skill)
    assert _statuses(world.plan(Vibe(owner="o", resources=(skill,)))) == ["update"]


@pytest.mark.needs_links
def test_unowned_foreign_link_conflicts(tmp_path: Path) -> None:
    world = World([FAKE])
    skill = _skill(tmp_path)
    other = _skill(tmp_path, "other")
    dest = world.home / ".shared-skills" / "sk"
    dest.parent.mkdir(parents=True)
    os.symlink(other.source, dest, target_is_directory=True)
    (change,) = world.plan(Vibe(owner="o", resources=(skill,))).changes
    assert change.status.value == "conflict"
    assert change.reason == "an entry with this name already exists"


@pytest.mark.needs_links
def test_other_owner_direct_link_conflicts(tmp_path: Path) -> None:
    world = World([FAKE])
    source_a = _skill(tmp_path / "a")
    source_b = _skill(tmp_path / "b")
    world.apply(world.plan(Vibe(owner="a", resources=(source_a,))))
    (change,) = world.plan(Vibe(owner="b", resources=(source_b,))).changes
    assert change.status.value == "conflict"
    assert "owned by a" in (change.reason or "")


def test_source_inside_store_blocked(tmp_path: Path) -> None:
    world = World([FAKE])
    folder = world.env.skill_store_dir() / "x" / "sk"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("---\nname: sk\ndescription: Test skill.\n---\n")
    (change,) = world.plan(Vibe(owner="o", resources=(Skill(id="sk", source=folder),))).changes
    assert change.status.value == "blocked"
    assert "inside the SetMyVibe skill store" in (change.reason or "")


@pytest.mark.needs_links
def test_source_with_nested_link_blocked(tmp_path: Path) -> None:
    world = World([FAKE])
    skill = _skill(tmp_path)
    os.symlink(tmp_path, skill.source / "loop", target_is_directory=True)
    (change,) = world.plan(Vibe(owner="o", resources=(skill,))).changes
    assert change.status.value == "blocked"
    assert "is a symbolic link inside a skill folder" in (change.reason or "")


def test_deleted_source_blocks_and_keeps_home(tmp_path: Path) -> None:
    world = World([FAKE])
    skill = _skill(tmp_path)
    vibe = Vibe(owner="o", resources=(skill,))
    world.apply(world.plan(vibe))
    shutil.rmtree(skill.source)
    plan = world.plan(vibe)
    assert [(c.status.value, c.resource_id) for c in plan.changes] == [("blocked", "skill:sk")]
    assert "does not exist" in (plan.changes[0].reason or "")
    assert (world.home / ".shared-skills" / "sk" / "SKILL.md").is_file()
    assert json.loads(world.paths.ledger.read_text())["records"]


def _folders_host(host_id: str, write: str, *reads: str) -> Host:
    return replace(
        FAKE,
        id=host_id,
        next_steps=lambda ctx: (f"Restart {host_id}.",),
        write_roots=lambda ctx: (ctx.env.home,),
        skills=SkillFolders(
            lambda ctx: ctx.env.home / write,
            lambda ctx: tuple(ctx.env.home / folder for folder in (write, *reads)),
        ),
    )


def _shared_world() -> World:
    # "reader" comes first and installs into its own folder, but it also reads ".shared".
    return World(
        [
            _folders_host("reader", ".own", ".shared"),
            _folders_host("alpha", ".shared"),
            _folders_host("beta", ".shared"),
        ]
    )


def test_skill_change_lists_every_reader_of_its_folder(tmp_path: Path) -> None:
    world = _shared_world()
    plan = world.plan(Vibe(owner="o", resources=(_skill(tmp_path),)))
    assert [(c.location.path.parent.name, c.host_ids) for c in plan.changes] == [
        (".own", ("reader",)),
        (".shared", ("reader", "alpha", "beta")),
    ]


def test_filtered_plan_reports_every_reader_of_a_shared_folder(tmp_path: Path) -> None:
    world = _shared_world()
    plan = world.plan(Vibe(owner="o", resources=(_skill(tmp_path),)), selection=("beta",))
    assert plan.host_ids == ("beta",)
    assert [(c.status.value, c.location.path.parent.name, c.host_ids) for c in plan.changes] == [
        ("create", ".shared", ("reader", "alpha", "beta"))
    ]


def test_filtered_plan_installs_where_the_full_plan_does(tmp_path: Path) -> None:
    world = _shared_world()
    vibe = Vibe(owner="o", resources=(_skill(tmp_path),))
    world.apply(world.plan(vibe, selection=("beta",)))
    assert world.ledger().for_owner("o")[0].host_ids == ("reader", "alpha", "beta")
    assert [c.status.value for c in world.plan(vibe).changes] == ["create", "keep"]


def test_skill_with_another_source_on_a_shared_folder_is_blocked(tmp_path: Path) -> None:
    world = _shared_world()
    other = _skill(tmp_path, "other")
    skill = replace(_skill(tmp_path), sources={"beta": other.source})
    shared = world.home / ".shared" / "sk"
    full = world.plan(Vibe(owner="o", resources=(skill,)))
    assert [(c.status.value, c.host_ids, c.reason) for c in full.changes if c.host_ids == ("beta",)] == [
        ("blocked", ("beta",), f"conflicts with alpha at {shared}")
    ]


def test_filtered_plan_cannot_replace_a_shared_skill_with_another_source(tmp_path: Path) -> None:
    world = _shared_world()
    other = _skill(tmp_path, "other")
    skill = replace(_skill(tmp_path), sources={"beta": other.source})
    plan = world.plan(Vibe(owner="o", resources=(skill,)), selection=("beta",))
    assert [(c.status.value, c.host_ids, c.reason) for c in plan.changes] == [
        ("blocked", ("beta",), f"conflicts with alpha at {world.home / '.shared' / 'sk'}")
    ]


def test_filtered_remove_reports_every_reader_of_a_shared_folder(tmp_path: Path) -> None:
    world = _shared_world()
    world.apply(world.plan(Vibe(owner="o", resources=(_skill(tmp_path),))))
    plan = world.remove_plan("o", selection=("alpha",))
    assert [(c.status.value, c.location.path.parent.name, c.host_ids) for c in plan.changes] == [
        ("remove", ".shared", ("reader", "alpha", "beta"))
    ]


def test_filtered_plan_gives_next_steps_only_for_selected_hosts(tmp_path: Path) -> None:
    plan = _shared_world().plan(Vibe(owner="o", resources=(_skill(tmp_path),)), selection=("beta",))
    assert plan.next_steps == ("Restart beta.",)


def _converting_host(host_id: str, write: str, syntax: SkillSyntax, *reads: str) -> Host:
    base = _folders_host(host_id, write, *reads)
    assert isinstance(base.skills, SkillFolders)
    return replace(
        base,
        skills=SkillFolders(base.skills.write_root, base.skills.read_roots, syntax=syntax),
    )


def _converting_world(alpha: SkillSyntax, beta: SkillSyntax, *, files: FilesystemPort | None = None) -> World:
    world = World(
        [
            _converting_host("reader", ".own", claude.SKILL_SYNTAX, ".shared"),
            _converting_host("alpha", ".shared", alpha),
            _converting_host("beta", ".shared", beta),
        ],
        files=files,
    )
    (world.home / ".fake").mkdir(parents=True, exist_ok=True)  # every host is configurable
    return world


def _manual_skill(tmp_path: Path) -> Skill:
    skill = _skill(tmp_path)
    text = "---\nname: sk\ndescription: Test skill.\ndisable-model-invocation: true\n---\n"
    (skill.source / "SKILL.md").write_text(text)
    return skill


def _shared_change(plan: Plan) -> Change:
    (change,) = [c for c in plan.changes if c.location.path.parent.name == ".shared"]
    return change


def test_shared_folder_is_converted_for_every_reader(tmp_path: Path) -> None:
    world = _converting_world(codex.SKILL_SYNTAX, claude.SKILL_SYNTAX)
    change = _shared_change(world.plan(Vibe(owner="o", resources=(_manual_skill(tmp_path),))))
    assert change.host_ids == ("reader", "alpha", "beta")
    assert isinstance(change.after, dict) and change.after["converted"] == ["agents/openai.yaml"]


def test_filtered_plan_converts_like_the_full_plan(tmp_path: Path) -> None:
    world = _converting_world(codex.SKILL_SYNTAX, claude.SKILL_SYNTAX)
    vibe = Vibe(owner="o", resources=(_manual_skill(tmp_path),))
    full = _shared_change(world.plan(vibe))
    assert _shared_change(world.plan(vibe, selection=("beta",))).desired_hash == full.desired_hash


def test_conversion_block_blocks_every_reader_of_the_folder(tmp_path: Path) -> None:
    world = _converting_world(STANDARD_SYNTAX, claude.SKILL_SYNTAX)
    change = _shared_change(world.plan(Vibe(owner="o", resources=(_manual_skill(tmp_path),))))
    assert change.status is ChangeStatus.BLOCKED
    assert change.host_ids == ("reader", "alpha", "beta")
    assert change.reason == "manual-only is not available in alpha"


def test_blocked_conversion_keeps_the_installed_copy(tmp_path: Path) -> None:
    world = _converting_world(STANDARD_SYNTAX, claude.SKILL_SYNTAX)
    world.apply(world.plan(Vibe(owner="o", resources=(_skill(tmp_path),))))
    plan = world.plan(Vibe(owner="o", resources=(_manual_skill(tmp_path),)))
    assert _shared_change(plan).status is ChangeStatus.BLOCKED
    assert "remove" not in _statuses(plan)


def test_copy_fallback_keeps_the_overrides(tmp_path: Path) -> None:
    world = _converting_world(codex.SKILL_SYNTAX, claude.SKILL_SYNTAX, files=NoSymlinkFilesystem())
    change = _shared_change(world.plan(Vibe(owner="o", resources=(_manual_skill(tmp_path),))))
    spec = change.edits[0].value
    assert isinstance(spec, TreeSpec) and spec.mode is InstallMode.COPY
    assert [rel for rel, _ in spec.overrides] == ["agents/openai.yaml"]
    assert "agents/openai.yaml" in cast(dict[str, str], change.hints["files"])


def test_conversion_notes_reach_the_change(tmp_path: Path) -> None:
    skill = _skill(tmp_path)
    (skill.source / "SKILL.md").write_text("---\nname: sk\ndescription: D.\nallowed-tools: Read\n---\n")
    world = _converting_world(STANDARD_SYNTAX, claude.SKILL_SYNTAX)
    change = _shared_change(world.plan(Vibe(owner="o", resources=(skill,))))
    assert "pre-approved-tools is lost for alpha" in change.notes
