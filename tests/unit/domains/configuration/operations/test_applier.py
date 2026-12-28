from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

from setmyvibe.contracts import (
    ApplyError,
    Artifact,
    CliSpec,
    ConflictError,
    Hook,
    HookEvent,
    InstallMode,
    Instructions,
    JournalPendingError,
    LockTimeoutError,
    McpServer,
    PlanStaleError,
    RollbackError,
    Setting,
    Skill,
    Vibe,
)
from setmyvibe.domains.configuration.contracts import ChangeStatus, Plan
from setmyvibe.domains.configuration.operations.recovery import recover_all
from setmyvibe.domains.configuration.operations.status import owner_status
from setmyvibe.integrations.filesystem import Filesystem
from setmyvibe.integrations.processes import Processes
from setmyvibe.shared.engine.hashing import content_hash
from tests.conftest import FakeCli
from tests.fakes.host import FAKE, FAKE_CLI, FAKE_TOML, converting_hosts, manual_only_skill
from tests.fakes.world import World

SERVER = McpServer(name="s", command="srv", args=("a",))


def _skill(tmp_path: Path, name: str = "sk") -> Skill:
    folder = tmp_path / "skills-src" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Test skill {name}.\n---\n")
    return Skill(id=name, source=folder)


def _big_vibe(tmp_path: Path, owner: str = "o") -> Vibe:
    hook = Hook(
        id="h",
        event=HookEvent.STOP,
        command=("python", "{artifact}"),
        artifacts={"*": Artifact(filename="x.py", content=b"print(1)\n")},
    )
    return Vibe(
        owner=owner,
        resources=(
            SERVER,
            _skill(tmp_path),
            hook,
            Instructions(id="rules", content="Be kind."),
            Setting(key="fake.tags", value=["a", "b"]),
        ),
    )


def test_apply_creates_and_records(tmp_path: Path) -> None:
    world = World([FAKE, FAKE_TOML])
    result = world.apply(world.plan(_big_vibe(tmp_path)))
    home = world.home
    assert json.loads((home / ".fake" / "config.jsonc").read_text())["servers"]["s"]["command"] == "srv"
    assert "[mcp_servers.s]" in (home / ".faketoml" / "config.toml").read_text()
    assert (home / ".fake" / "RULES.md").read_text().startswith("<!-- setmyvibe:begin o/rules -->")
    assert (home / ".shared-skills" / "sk" / "SKILL.md").is_file()
    assert (home / ".fake" / "hooks" / "o" / "x.py").read_bytes() == b"print(1)\n"
    assert json.loads((home / ".fake" / "hooks.json").read_text())["hooks"]["stop"][0]["command"].startswith("python ")
    assert result.log_path.parent == world.paths.logs
    assert len(world.ledger().records) >= 7
    assert not list(world.paths.journal.iterdir())


def test_second_apply_writes_nothing(tmp_path: Path) -> None:
    world = World([FAKE, FAKE_TOML])
    vibe = _big_vibe(tmp_path)
    world.apply(world.plan(vibe))
    before = world.snapshot()
    mtimes = {p: p.stat().st_mtime_ns for p in world.home.rglob("*") if p.is_file() and not p.is_symlink()}
    ledger_before = world.paths.ledger.read_bytes()
    second = world.plan(vibe)
    assert {c.status for c in second.changes} <= {ChangeStatus.KEEP, ChangeStatus.BLOCKED}
    world.apply(second)
    assert world.snapshot() == before
    assert {p: p.stat().st_mtime_ns for p in mtimes} == mtimes
    assert world.paths.ledger.read_bytes() == ledger_before


def test_conflicting_plan_creates_no_folders(tmp_path: Path) -> None:
    world = World([FAKE, FAKE_TOML])
    foreign = world.home / ".shared-skills" / "sk"
    foreign.mkdir(parents=True)
    (foreign / "SKILL.md").write_text("different")
    vibe = Vibe(owner="o", resources=(SERVER, _skill(tmp_path)))
    before = world.snapshot(folders=True)
    with pytest.raises(ConflictError):
        world.apply(world.plan(vibe))
    assert world.snapshot(folders=True) == before
    assert not (world.home / ".fake").exists()


def test_remove_restores_bytes(tmp_path: Path) -> None:
    world = World([FAKE, FAKE_TOML])
    config = world.home / ".fake" / "config.jsonc"
    config.parent.mkdir(parents=True)
    config.write_bytes(b'{\r\n  // mine\r\n  "keep": 1\r\n}\r\n')
    toml = world.home / ".faketoml" / "config.toml"
    toml.parent.mkdir(parents=True)
    toml.write_bytes(b'# note\nmodel = "x"\n')
    rules = world.home / ".fake" / "RULES.md"
    rules.write_bytes(b"# Rules\n")
    before = world.snapshot()
    world.apply(world.plan(_big_vibe(tmp_path)))
    assert world.snapshot() != before
    removal = world.remove_plan("o")
    assert removal.writes
    world.apply(removal)
    after = world.snapshot()
    after.pop(".fake/hooks.json", None)
    assert {k: v for k, v in after.items() if not k.startswith(".shared-skills")} == before
    assert not (world.home / ".shared-skills" / "sk").exists()
    assert world.ledger().records == () and dict(world.ledger().vibes) == {}


def test_conflict_without_take_over_raises(tmp_path: Path) -> None:
    world = World([FAKE])
    config = world.home / ".fake" / "config.jsonc"
    config.parent.mkdir(parents=True)
    config.write_text('{"servers": {"s": {"command": "theirs"}}}\n')
    plan = world.plan(Vibe(owner="o", resources=(SERVER,)))
    with pytest.raises(ConflictError):
        world.apply(plan)
    assert "theirs" in config.read_text()
    world.apply(world.plan(Vibe(owner="o", resources=(SERVER,)), take_over={"mcp:s"}))
    assert '"srv"' in config.read_text()


def test_stale_plan_raises_before_write(tmp_path: Path) -> None:
    world = World([FAKE, FAKE_TOML])
    plan = world.plan(_big_vibe(tmp_path))
    config = world.home / ".fake" / "config.jsonc"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text('{"racing": true}\n')
    before = world.snapshot()
    with pytest.raises(PlanStaleError, match="The plan is stale"):
        world.apply(plan)
    assert world.snapshot() == before


def test_failure_rolls_back_every_file(tmp_path: Path) -> None:
    world = World([FAKE, FAKE_TOML], failing_skills=True)
    config = world.home / ".fake" / "config.jsonc"
    config.parent.mkdir(parents=True)
    config.write_text('{"keep": 1}\n')
    before = world.snapshot()
    plan = world.plan(_big_vibe(tmp_path))

    with pytest.raises(ApplyError, match="injected tree failure"):
        world.apply(plan)
    assert world.snapshot() == before
    assert world.ledger().records == ()
    assert not list(world.paths.journal.iterdir())


def test_cli_failure_rolls_back_cli_steps(tmp_path: Path, fake_cli: FakeCli) -> None:
    world = World([FAKE_CLI])
    first = Vibe(owner="o", resources=(McpServer(name="s", command="one"),))
    world.apply(world.plan(first))
    claude_json = world.home / ".claude.json"
    assert json.loads(claude_json.read_text())["mcpServers"]["s"]["command"] == "one"
    update = world.plan(Vibe(owner="o", resources=(McpServer(name="s", command="two"),)))
    assert [c.status for c in update.changes] == [ChangeStatus.UPDATE]
    # the delete succeeds, then the add fails: the old registration must come back
    fake_cli.fail_on('"command":"two"')
    with pytest.raises(ApplyError):
        world.apply(update)
    fake_cli.clear_failure()
    assert json.loads(claude_json.read_text())["mcpServers"]["s"]["command"] == "one"
    assert world.ledger().records[0].content_hash == world.plan(first).changes[0].desired_hash


def test_cli_apply_and_remove(tmp_path: Path, fake_cli: FakeCli) -> None:
    world = World([FAKE_CLI])
    world.apply(world.plan(Vibe(owner="o", resources=(McpServer(name="s", command="one"),))))
    calls = [c["argv"][:3] for c in fake_cli.calls()]  # type: ignore[index]
    assert ["claude", "mcp", "add-json"] in calls
    world.apply(world.remove_plan("o"))
    assert "s" not in json.loads((world.home / ".claude.json").read_text()).get("mcpServers", {})


def test_cli_entry_that_cannot_be_restored_is_reported(
    tmp_path: Path, fake_cli: FakeCli, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = World([FAKE, FAKE_CLI])
    claude_json = world.home / ".claude.json"
    before = world.snapshot()
    plan = world.plan(Vibe(owner="o", resources=(McpServer(name="s", command="one"), _skill(tmp_path))))

    real_run_cli = Processes.run_cli

    def storing_another_value(self: Processes, spec: CliSpec, *, timeout: float = 30) -> None:
        real_run_cli(self, spec, timeout=timeout)
        data = json.loads(claude_json.read_text(encoding="utf-8"))
        data["mcpServers"]["s"]["added"] = True
        claude_json.write_text(json.dumps(data), encoding="utf-8")

    monkeypatch.setattr(Processes, "run_cli", storing_another_value)
    with pytest.raises(RollbackError, match=r'\["mcpServers", "s"\]'):
        world.apply(plan)
    after = world.snapshot()
    assert json.loads(after.pop(".claude.json"))["mcpServers"]["s"]["added"] is True
    assert after == before
    log = "".join(path.read_text(encoding="utf-8") for path in world.paths.logs.glob("*.log"))
    assert '["mcpServers", "s"]' in log
    assert "every change was rolled back" not in log
    # The journal stays: recover names the entry until it is removed by hand.
    with pytest.raises(JournalPendingError, match=r'\["mcpServers", "s"\]'):
        recover_all(env=world.env, services=world.services)
    data = json.loads(claude_json.read_text(encoding="utf-8"))
    del data["mcpServers"]["s"]
    claude_json.write_text(json.dumps(data), encoding="utf-8")
    assert [action for _, action in recover_all(env=world.env, services=world.services).recovered] == ["rolled-back"]
    assert not list(world.paths.journal.iterdir())


def test_vibe_registered_in_ledger(tmp_path: Path) -> None:
    world = World([FAKE])
    vibe = Vibe(owner="o", resources=(SERVER,))
    world.apply(world.plan(vibe))
    registration = world.ledger().vibes["o"]
    assert registration.digest == vibe.digest() and registration.host_ids == ("fake",)
    assert Vibe.from_json(registration.vibe) == vibe


def test_backups_pruned_to_ten(tmp_path: Path) -> None:
    world = World([FAKE])
    for i in range(13):
        world.apply(world.plan(Vibe(owner="o", resources=(McpServer(name="s", command=f"c{i}"),))))
    assert len(list(world.paths.backups.iterdir())) <= 10


CHILD = """
import sys, time
from pathlib import Path
from setmyvibe.domains.configuration.operations.state import StatePaths
from setmyvibe.integrations.filesystem import FileLock
from tests.fakes.services import current_env
env = current_env()
paths = StatePaths(env)
root = Path(sys.argv[2])
with FileLock(paths.host_lock_path(root), timeout=5):
    Path(sys.argv[1]).write_text("locked")
    time.sleep(3)
"""


def test_lock_timeout_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SETMYVIBE_LOCK_TIMEOUT", "0.3")
    world = World([FAKE])
    plan = world.plan(Vibe(owner="o", resources=(SERVER,)))
    flag = tmp_path / "flag"
    child = subprocess.Popen([sys.executable, "-c", CHILD, str(flag), str(world.home / ".fake")])
    try:
        deadline = time.monotonic() + 10
        while not flag.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        with pytest.raises(LockTimeoutError):
            world.apply(plan)
    finally:
        child.wait(timeout=10)


def _link(world: World) -> Path:
    return world.home / ".shared-skills" / "sk"


@pytest.mark.needs_links
def test_symlink_skill_links_into_store(tmp_path: Path) -> None:
    world = World([FAKE, FAKE_TOML])
    world.apply(world.plan(Vibe(owner="o", resources=(_skill(tmp_path),))))
    target = Filesystem().link_target(_link(world))
    assert target is not None
    assert target.is_relative_to(world.env.skill_store_dir())
    assert not target.is_relative_to(tmp_path / "skills-src")


@pytest.mark.needs_links
def test_shared_folder_has_one_link_and_one_store_entry(tmp_path: Path) -> None:
    world = World([FAKE, FAKE_TOML])
    world.apply(world.plan(Vibe(owner="o", resources=(_skill(tmp_path),))))
    (record,) = [r for r in world.ledger().records if r.resource_id == "skill:sk"]
    assert record.host_ids == ("fake", "faketoml")
    assert len(list((world.env.skill_store_dir() / "o" / "sk").iterdir())) == 1


def test_deleted_source_keeps_installed_skill(tmp_path: Path) -> None:
    world = World([FAKE, FAKE_TOML])
    skill = _skill(tmp_path)
    world.apply(world.plan(Vibe(owner="o", resources=(skill,))))
    shutil.rmtree(skill.source)
    assert (_link(world) / "SKILL.md").read_text().startswith("---")


def test_update_replaces_store_and_keeps_link(tmp_path: Path) -> None:
    world = World([FAKE])
    skill = _skill(tmp_path)
    vibe = Vibe(owner="o", resources=(skill,))
    world.apply(world.plan(vibe))
    before = Filesystem().link_target(_link(world))
    (skill.source / "SKILL.md").write_text("---\nname: sk\ndescription: New text.\n---\n")
    world.apply(world.plan(vibe))
    assert Filesystem().link_target(_link(world)) == before
    assert (_link(world) / "SKILL.md").read_text() == "---\nname: sk\ndescription: New text.\n---\n"


def test_remove_deletes_link_and_store(tmp_path: Path) -> None:
    world = World([FAKE])
    world.apply(world.plan(Vibe(owner="o", resources=(_skill(tmp_path),))))
    world.apply(world.remove_plan("o"))
    assert not _link(world).is_symlink()
    assert not (world.env.skill_store_dir() / "o").exists()


def test_failed_apply_rolls_back_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    world = World([FAKE])
    plan = world.plan(Vibe(owner="o", resources=(_skill(tmp_path),)))

    def boom(_m: object) -> None:
        raise ApplyError("boom")

    monkeypatch.setattr("setmyvibe.domains.configuration.operations.applier._verify", boom)
    with pytest.raises(ApplyError, match="boom"):
        world.apply(plan)
    assert not _link(world).is_symlink()
    assert not (world.env.skill_store_dir() / "o").exists()
    assert world.ledger().records == ()


@pytest.mark.needs_links
def test_failed_remove_restores_link_and_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    world = World([FAKE])
    world.apply(world.plan(Vibe(owner="o", resources=(_skill(tmp_path),))))
    target = Filesystem().link_target(_link(world))
    assert target is not None
    before = (target / "SKILL.md").read_bytes()
    plan = world.remove_plan("o")

    def boom(_m: object) -> None:
        raise ApplyError("boom")

    monkeypatch.setattr("setmyvibe.domains.configuration.operations.applier._verify", boom)
    with pytest.raises(ApplyError, match="boom"):
        world.apply(plan)
    assert Filesystem().link_target(_link(world)) == target
    assert (target / "SKILL.md").read_bytes() == before


@pytest.mark.needs_links
def test_direct_link_migration_apply(tmp_path: Path) -> None:
    world = World([FAKE])
    skill = _skill(tmp_path)
    vibe = Vibe(owner="o", resources=(skill,))
    world.apply(world.plan(vibe))
    link = _link(world)
    link.unlink()
    os.symlink(skill.source, link, target_is_directory=True)
    ledger = world.ledger()
    (record,) = ledger.records
    old = replace(
        record,
        content_hash=content_hash("link:" + skill.source.as_posix()),
        hints={"mode": "symlink", "target": skill.source.as_posix(), "files": {}},
    )
    ledger.with_changes(add=[old]).save(world.paths, world.services)
    world.apply(world.plan(vibe))
    assert Filesystem().link_target(link) == world.env.skill_store_entry("o", "sk", link)


def _modes(world: World, skill: Skill, first: InstallMode, second: InstallMode, **kwargs: object) -> Plan:
    world.apply(world.plan(Vibe(owner="o", resources=(replace(skill, install_mode=first),))))
    return world.plan(Vibe(owner="o", resources=(replace(skill, install_mode=second),)), **kwargs)  # type: ignore[arg-type]


def _states(world: World) -> set[str]:
    return {row.state for row in owner_status("o", world.ledger(), services=world.services)}


@pytest.mark.needs_links
def test_symlink_to_copy_updates_and_drops_the_store_entry(tmp_path: Path) -> None:
    world = World([FAKE])
    skill = _skill(tmp_path)
    plan = _modes(world, skill, InstallMode.SYMLINK, InstallMode.COPY)
    assert [(c.status, c.reason) for c in plan.changes] == [(ChangeStatus.UPDATE, None)]
    world.apply(plan)
    assert not _link(world).is_symlink() and _link(world).is_dir()
    assert (_link(world) / "SKILL.md").read_bytes() == (skill.source / "SKILL.md").read_bytes()
    assert not (world.env.skill_store_dir() / "o").exists()
    assert _states(world) == {"ok"}


@pytest.mark.needs_links
def test_copy_to_symlink_updates_into_the_store(tmp_path: Path) -> None:
    world = World([FAKE])
    plan = _modes(world, _skill(tmp_path), InstallMode.COPY, InstallMode.SYMLINK)
    assert [(c.status, c.reason) for c in plan.changes] == [(ChangeStatus.UPDATE, None)]
    world.apply(plan)
    target = Filesystem().link_target(_link(world))
    assert target is not None and target.is_relative_to(world.env.skill_store_dir())
    assert _states(world) == {"ok"}


@pytest.mark.needs_links
def test_mode_switch_of_a_relinked_skill_is_a_conflict(tmp_path: Path) -> None:
    world = World([FAKE])
    skill = _skill(tmp_path)
    world.apply(world.plan(Vibe(owner="o", resources=(skill,))))
    elsewhere = _skill(tmp_path, "elsewhere").source
    _link(world).unlink()
    os.symlink(elsewhere, _link(world), target_is_directory=True)
    plan = world.plan(Vibe(owner="o", resources=(replace(skill, install_mode=InstallMode.COPY),)))
    assert [(c.status, c.reason) for c in plan.changes] == [(ChangeStatus.CONFLICT, "changed outside SetMyVibe")]


def test_mode_switch_of_an_edited_store_copy_is_a_conflict(tmp_path: Path) -> None:
    world = World([FAKE])
    skill = _skill(tmp_path)
    world.apply(world.plan(Vibe(owner="o", resources=(skill,))))
    (_link(world) / "SKILL.md").write_text("edited")
    plan = world.plan(Vibe(owner="o", resources=(replace(skill, install_mode=InstallMode.COPY),)))
    assert [(c.status, c.reason) for c in plan.changes] == [(ChangeStatus.CONFLICT, "changed outside SetMyVibe")]


def test_mode_switch_of_an_edited_copy_is_a_conflict(tmp_path: Path) -> None:
    world = World([FAKE])
    skill = replace(_skill(tmp_path), install_mode=InstallMode.COPY)
    world.apply(world.plan(Vibe(owner="o", resources=(skill,))))
    (_link(world) / "SKILL.md").write_text("edited")
    plan = world.plan(Vibe(owner="o", resources=(replace(skill, install_mode=InstallMode.SYMLINK),)))
    assert [(c.status, c.reason) for c in plan.changes] == [(ChangeStatus.CONFLICT, "changed outside SetMyVibe")]


@pytest.mark.needs_links
def test_mode_switch_on_a_shared_folder_is_one_update(tmp_path: Path) -> None:
    world = World([FAKE, FAKE_TOML])
    plan = _modes(world, _skill(tmp_path), InstallMode.SYMLINK, InstallMode.COPY, selection=("faketoml",))
    assert [(c.status, c.host_ids) for c in plan.changes] == [(ChangeStatus.UPDATE, ("fake", "faketoml"))]


@pytest.mark.needs_links
def test_failed_mode_switch_restores_link_and_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    world = World([FAKE])
    plan = _modes(world, _skill(tmp_path), InstallMode.SYMLINK, InstallMode.COPY)
    target = Filesystem().link_target(_link(world))
    assert target is not None
    before = (target / "SKILL.md").read_bytes()

    def boom(_m: object) -> None:
        raise ApplyError("boom")

    monkeypatch.setattr("setmyvibe.domains.configuration.operations.applier._verify", boom)
    with pytest.raises(ApplyError, match="boom"):
        world.apply(plan)
    assert Filesystem().link_target(_link(world)) == target
    assert (target / "SKILL.md").read_bytes() == before
    assert _states(world) == {"ok"}


@pytest.mark.needs_links
def test_converted_skill_symlink_mode(tmp_path: Path) -> None:
    world = World(converting_hosts())
    skill = manual_only_skill(tmp_path)
    vibe = Vibe(owner="o", resources=(skill,))
    world.apply(world.plan(vibe))
    assert (_link(world) / "agents" / "openai.yaml").is_file()
    assert Filesystem().link_target(_link(world)) is not None
    assert not (skill.source / "agents").exists()
    assert [c.status for c in world.plan(vibe).changes] == [ChangeStatus.KEEP]


def test_converted_skill_copy_mode(tmp_path: Path) -> None:
    world = World(converting_hosts())
    skill = replace(manual_only_skill(tmp_path), install_mode=InstallMode.COPY)
    vibe = Vibe(owner="o", resources=(skill,))
    world.apply(world.plan(vibe))
    assert not _link(world).is_symlink() and (_link(world) / "agents" / "openai.yaml").is_file()
    (record,) = world.ledger().records
    assert "agents/openai.yaml" in cast(dict[str, str], record.hints["files"])
    assert [c.status for c in world.plan(vibe).changes] == [ChangeStatus.KEEP]


@pytest.mark.needs_links
def test_converted_skill_remove(tmp_path: Path) -> None:
    world = World(converting_hosts())
    world.apply(world.plan(Vibe(owner="o", resources=(manual_only_skill(tmp_path),))))
    store = Filesystem().link_target(_link(world))
    assert store is not None
    world.apply(world.remove_plan("o"))
    assert not _link(world).is_symlink() and not store.exists()
