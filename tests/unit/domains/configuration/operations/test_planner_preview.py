from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

import pytest

from setmyvibe.contracts import Artifact, Hook, HookEvent, Instructions, McpServer, Scope, ScopeKind, Skill, Vibe
from setmyvibe.domains.configuration.engine.payloads import change_payload
from setmyvibe.shared.engine.hosts.base import Host
from tests.fakes.host import FAKE, FAKE_TOML
from tests.fakes.world import World


def _diff(world: World, vibe: Vibe) -> str:
    return "".join(str(change_payload(c)["diff"]) for c in world.plan(vibe).changes)


def _plugin(content: bytes) -> Hook:
    return Hook(id="h", event=HookEvent.STOP, artifacts={"faketoml": Artifact(filename="x.py", content=content)})


def test_hook_artifact_shows_its_text(tmp_path: Path) -> None:
    world = World([FAKE_TOML])
    first = Vibe(owner="o", resources=(_plugin(b"import os\nprint(1)\n"),))
    assert "+print(1)" in _diff(world, first)
    world.apply(world.plan(first))
    update = _diff(world, Vibe(owner="o", resources=(_plugin(b"import os\nprint(2)\n"),)))
    assert "-print(1)" in update and "+print(2)" in update and "sha256" not in update
    removed = _diff(world, Vibe(owner="o", resources=()))
    assert "-print(1)" in removed


def test_binary_artifact_shows_size_and_hash(tmp_path: Path) -> None:
    diff = _diff(World([FAKE_TOML]), Vibe(owner="o", resources=(_plugin(b"\x00\x01\xff"),)))
    assert '"bytes": 3' in diff and "sha256" in diff


def test_instructions_show_their_text(tmp_path: Path) -> None:
    rules = Instructions(id="i", content="Check every claim.")
    assert "+Check every claim." in _diff(World([FAKE]), Vibe(owner="o", resources=(rules,)))


def _skill(tmp_path: Path, files: list[str]) -> Skill:
    folder = tmp_path / "skills-src" / "sk"
    for name in files:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text("x\n")
    (folder / "SKILL.md").write_text("---\nname: sk\ndescription: D.\n---\n")
    return Skill(id="sk", source=folder)


def test_skill_change_lists_its_files_scripts_first(tmp_path: Path) -> None:
    skill = _skill(tmp_path, ["notes.md", "scripts/run.sh", "tool.py"])
    world = World([FAKE])
    vibe = Vibe(owner="o", resources=(skill,))
    (change,) = world.plan(vibe).changes
    assert "files: scripts/run.sh, tool.py, SKILL.md, notes.md" in change.notes
    world.apply(world.plan(vibe))
    (kept,) = world.plan(vibe).changes
    assert not [n for n in kept.notes if n.startswith("files: ")]


def test_skill_file_list_is_limited(tmp_path: Path) -> None:
    skill = _skill(tmp_path, [f"f{i:02}.md" for i in range(25)])
    (change,) = World([FAKE]).plan(Vibe(owner="o", resources=(skill,))).changes
    (note,) = [n for n in change.notes if n.startswith("files: ")]
    assert note.count(", ") == 19 and note.endswith(" and 6 more")


def _linked_project(tmp_path: Path) -> tuple[Path, Path]:
    project, outside = tmp_path / "proj", tmp_path / "outside"
    project.mkdir()
    outside.mkdir()
    try:
        os.symlink(outside, project / ".fake", target_is_directory=True)
    except OSError:
        pytest.skip("symbolic links are not available")
    return project, outside


@pytest.mark.parametrize("variant", [None, "local"])
def test_a_linked_folder_that_leaves_the_project_is_named(tmp_path: Path, variant: str | None) -> None:
    project, outside = _linked_project(tmp_path)
    host: Host = FAKE if variant is None else _with_local(FAKE)
    world = World([host])
    scope = Scope(kind=ScopeKind.PROJECT, project=project, variant=variant)
    vibe = Vibe(owner="o", resources=(McpServer(name="s", command="srv"),))
    (change,) = world.plan(vibe, scope=scope).changes
    assert change.status.value == "create"
    note = f"writes through the link {project / '.fake'} to {outside.resolve() / 'config.jsonc'}"
    assert note in change.notes
    world.apply(world.plan(vibe, scope=scope))
    (removal,) = world.remove_plan("o", scope=scope).changes
    assert note in removal.notes


def _with_local(host: Host) -> Host:
    return replace(host, variants=("local",))


def test_a_folder_inside_the_project_needs_no_note(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    scope = Scope(kind=ScopeKind.PROJECT, project=project)
    plan = World([FAKE]).plan(Vibe(owner="o", resources=(McpServer(name="s", command="srv"),)), scope=scope)
    assert plan.changes[0].notes == ()
