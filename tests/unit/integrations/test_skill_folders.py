from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from setmyvibe.contracts import (
    ApplyError,
    InstallMode,
    InvalidInputError,
    JsonValue,
    TreeSpec,
    TreeState,
    record_store,
    tree_spec_from_json,
    tree_spec_to_json,
)
from setmyvibe.domains.configuration.engine import skill_tree
from setmyvibe.integrations.filesystem import Filesystem, plain_link_text
from setmyvibe.integrations.skill_folders import SkillFolders
from setmyvibe.shared.engine.hashing import content_hash

FILES = Filesystem()
FOLDERS = SkillFolders(FILES)


def desired_state_hash(spec: TreeSpec, tree_hash: skill_tree.TreeHash = FILES.tree_hash) -> str:
    return skill_tree.desired_state_hash(spec, tree_hash)


def place_tree(dest: Path, spec: TreeSpec) -> dict[str, JsonValue]:
    return FOLDERS.place(dest, spec)


def observe_tree(dest: Path, store: Path | None = None) -> TreeState:
    return FOLDERS.observe(dest, store)


def remove_tree(dest: Path, hints: dict[str, JsonValue]) -> None:
    FOLDERS.remove(dest, hints)


def restore_tree(dest: Path, backup: Path | None, hints: dict[str, JsonValue]) -> None:
    FOLDERS.restore(dest, backup, hints)


def link_target(path: Path) -> Path | None:
    return FILES.link_target(path)


def can_symlink(folder: Path) -> bool:
    return FILES.can_symlink(folder)


def _skill(folder: Path) -> Path:
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("---\nname: s\n---\n")
    return folder


def _link_spec(src: Path, tmp_path: Path) -> TreeSpec:
    return TreeSpec(source=src, mode=InstallMode.SYMLINK, store=tmp_path / "store" / "o" / "s" / "k")


def _needs_links(tmp_path: Path) -> None:
    if not FILES.can_symlink(tmp_path / "linkprobe"):
        pytest.skip("symbolic links are not available")


def test_place_link_and_remove(tmp_path: Path) -> None:
    _needs_links(tmp_path)
    src = _skill(tmp_path / "src")
    dest = tmp_path / "skills" / "s"
    spec = _link_spec(src, tmp_path)
    hints = place_tree(dest, spec)
    state = observe_tree(dest, spec.store)
    assert state.kind == "link" and state.hash == desired_state_hash(spec)
    remove_tree(dest, hints)
    assert observe_tree(dest).kind == "absent"
    assert src.exists()


def test_place_copy_and_remove(tmp_path: Path) -> None:
    src = _skill(tmp_path / "src")
    spec = TreeSpec(source=src, mode=InstallMode.COPY)
    dest = tmp_path / "skills" / "s"
    hints = FOLDERS.place(dest, spec)
    state = FOLDERS.observe(dest)
    assert state.kind == "dir" and state.hash == desired_state_hash(spec, FILES.tree_hash)
    assert hints["files"] != {}
    FOLDERS.remove(dest, hints)
    assert not dest.exists()


def test_remove_refuses_changed_copy(tmp_path: Path) -> None:
    src = _skill(tmp_path / "src")
    dest = tmp_path / "s"
    hints = FOLDERS.place(dest, TreeSpec(source=src, mode=InstallMode.COPY))
    (dest / "SKILL.md").write_text("changed")
    with pytest.raises(ApplyError, match="changed since"):
        FOLDERS.remove(dest, hints)
    assert dest.exists()


def test_remove_refuses_foreign_link(tmp_path: Path) -> None:
    _needs_links(tmp_path)
    src = _skill(tmp_path / "src")
    other = _skill(tmp_path / "other")
    dest = tmp_path / "s"
    hints = place_tree(dest, _link_spec(src, tmp_path))
    dest.unlink()
    os.symlink(other, dest, target_is_directory=True)
    with pytest.raises(ApplyError):
        FOLDERS.remove(dest, hints)
    assert dest.is_symlink()


def test_observe_states(tmp_path: Path) -> None:
    assert FOLDERS.observe(tmp_path / "none").kind == "absent"
    (tmp_path / "file").write_text("x")
    assert FOLDERS.observe(tmp_path / "file").kind == "other"
    _skill(tmp_path / "dir")
    assert FOLDERS.observe(tmp_path / "dir").kind == "dir"


def test_place_refuses_existing_destination(tmp_path: Path) -> None:
    src = _skill(tmp_path / "src")
    dest = _skill(tmp_path / "dest")
    with pytest.raises(ApplyError):
        place_tree(dest, TreeSpec(source=src, mode=InstallMode.COPY))


def test_link_points_at_store_copy(tmp_path: Path) -> None:
    _needs_links(tmp_path)
    src = _skill(tmp_path / "src")
    spec = _link_spec(src, tmp_path)
    dest = tmp_path / "skills" / "s"
    place_tree(dest, spec)
    assert spec.store is not None
    assert link_target(dest) == spec.store
    assert (spec.store / "SKILL.md").read_text() == (src / "SKILL.md").read_text()
    assert observe_tree(dest, spec.store).hash == desired_state_hash(spec)


def test_store_survives_source_removal(tmp_path: Path) -> None:
    _needs_links(tmp_path)
    src = _skill(tmp_path / "src")
    dest = tmp_path / "skills" / "s"
    place_tree(dest, _link_spec(src, tmp_path))
    shutil.rmtree(src)
    assert (dest / "SKILL.md").exists()


def test_store_content_change_changes_hash(tmp_path: Path) -> None:
    _needs_links(tmp_path)
    src = _skill(tmp_path / "src")
    spec = _link_spec(src, tmp_path)
    dest = tmp_path / "skills" / "s"
    place_tree(dest, spec)
    assert spec.store is not None
    (spec.store / "SKILL.md").write_text("changed")
    assert observe_tree(dest, spec.store).hash != desired_state_hash(spec)


def test_remove_deletes_store_and_empty_parents(tmp_path: Path) -> None:
    _needs_links(tmp_path)
    src = _skill(tmp_path / "src")
    spec = _link_spec(src, tmp_path)
    assert spec.store is not None
    dest = tmp_path / "skills" / "s"
    hints = place_tree(dest, spec)
    remove_tree(dest, hints)
    assert not dest.is_symlink()
    assert not spec.store.exists()
    assert not spec.store.parent.exists()
    assert not spec.store.parent.parent.exists()


def test_place_replaces_stale_store_entry(tmp_path: Path) -> None:
    _needs_links(tmp_path)
    src = _skill(tmp_path / "src")
    spec = _link_spec(src, tmp_path)
    assert spec.store is not None
    spec.store.mkdir(parents=True)
    (spec.store / "old.txt").write_text("old")
    place_tree(tmp_path / "skills" / "s", spec)
    assert not (spec.store / "old.txt").exists()
    assert (spec.store / "SKILL.md").exists()
    assert [p.name for p in spec.store.parent.iterdir()] == [spec.store.name]


def test_restore_rebuilds_store_from_backup(tmp_path: Path) -> None:
    _needs_links(tmp_path)
    src = _skill(tmp_path / "src")
    spec = _link_spec(src, tmp_path)
    assert spec.store is not None
    dest = tmp_path / "skills" / "s"
    hints = place_tree(dest, spec)
    shutil.copytree(spec.store, tmp_path / "bak")
    remove_tree(dest, hints)
    restore_tree(dest, tmp_path / "bak", hints)
    assert link_target(dest) == spec.store
    assert (spec.store / "SKILL.md").read_text() == (src / "SKILL.md").read_text()


def test_restore_replaces_store_written_by_a_failed_place(tmp_path: Path) -> None:
    # A crash between the store write and the link of an update leaves new content at the store path.
    _needs_links(tmp_path)
    src = _skill(tmp_path / "src")
    spec = _link_spec(src, tmp_path)
    assert spec.store is not None
    dest = tmp_path / "skills" / "s"
    hints = place_tree(dest, spec)
    shutil.copytree(spec.store, tmp_path / "bak")
    remove_tree(dest, hints)
    _skill(spec.store)
    (spec.store / "SKILL.md").write_text("new content")
    restore_tree(dest, tmp_path / "bak", hints)
    assert link_target(dest) == spec.store
    assert (spec.store / "SKILL.md").read_text() == (src / "SKILL.md").read_text()


def test_direct_link_hash_is_the_plain_link_hash(tmp_path: Path) -> None:
    _needs_links(tmp_path)
    src = _skill(tmp_path / "src")
    dest = tmp_path / "s"
    os.symlink(src, dest, target_is_directory=True)
    expected = content_hash("link:" + src.as_posix())
    assert observe_tree(dest).hash == expected
    assert observe_tree(dest, tmp_path / "other").hash == expected


def test_tree_spec_requires_store_only_for_symlink(tmp_path: Path) -> None:
    with pytest.raises(InvalidInputError):
        TreeSpec(source=tmp_path, mode=InstallMode.SYMLINK)
    with pytest.raises(InvalidInputError):
        TreeSpec(source=tmp_path, mode=InstallMode.COPY, store=tmp_path)


def test_record_store() -> None:
    assert record_store({"store": ""}) is None
    assert record_store({}) is None
    assert record_store({"store": "/a"}) == Path("/a")


_OVERRIDES = (
    ("SKILL.md", b"---\nname: converted\n---\n"),
    ("agents/openai.yaml", b"policy: {}\n"),
    ("notes.md", None),
)


def _assert_converted(folder: Path) -> None:
    assert (folder / "SKILL.md").read_bytes() == _OVERRIDES[0][1]
    assert (folder / "agents" / "openai.yaml").read_bytes() == _OVERRIDES[1][1]
    assert not (folder / "notes.md").exists()


def test_place_copy_writes_overrides(tmp_path: Path) -> None:
    src = _skill(tmp_path / "src")
    (src / "notes.md").write_text("n")
    spec = TreeSpec(source=src, mode=InstallMode.COPY, overrides=_OVERRIDES)
    dest = tmp_path / "skills" / "s"
    place_tree(dest, spec)
    _assert_converted(dest)
    assert (src / "notes.md").exists() and not (src / "agents").exists()
    assert observe_tree(dest).hash == desired_state_hash(spec)


def test_place_link_writes_overrides_into_the_store(tmp_path: Path) -> None:
    _needs_links(tmp_path)
    src = _skill(tmp_path / "src")
    (src / "notes.md").write_text("n")
    store = tmp_path / "store" / "o" / "s" / "k"
    spec = TreeSpec(source=src, mode=InstallMode.SYMLINK, store=store, overrides=_OVERRIDES)
    dest = tmp_path / "skills" / "s"
    place_tree(dest, spec)
    _assert_converted(store)
    assert (src / "notes.md").exists() and not (src / "agents").exists()
    assert observe_tree(dest, store).hash == desired_state_hash(spec)


@pytest.mark.parametrize("overrides", [(), _OVERRIDES])
def test_tree_spec_json_round_trip(tmp_path: Path, overrides: tuple[tuple[str, bytes | None], ...]) -> None:
    copy = TreeSpec(source=tmp_path / "src", mode=InstallMode.COPY, overrides=overrides)
    link = TreeSpec(source=tmp_path / "src", mode=InstallMode.SYMLINK, store=tmp_path / "st", overrides=overrides)
    for spec in (copy, link):
        assert tree_spec_from_json(json.loads(json.dumps(tree_spec_to_json(spec)))) == spec


@pytest.mark.parametrize("mode", [InstallMode.COPY, InstallMode.SYMLINK])
def test_a_link_in_an_installed_skill_is_a_change_that_restores_as_a_link(tmp_path: Path, mode: InstallMode) -> None:
    _needs_links(tmp_path)
    src = _skill(tmp_path / "src")
    dest = tmp_path / "skills" / "s"
    spec = _link_spec(src, tmp_path) if mode is InstallMode.SYMLINK else TreeSpec(source=src, mode=mode)
    hints = place_tree(dest, spec)
    outside = tmp_path / "outside"
    outside.write_text("keep me")
    os.symlink(outside, dest / "python")
    assert observe_tree(dest, spec.store).hash != desired_state_hash(spec)
    backup = tmp_path / "backup"
    FILES.copy_tree(spec.store or dest, backup)
    if mode is InstallMode.COPY:
        with pytest.raises(ApplyError, match="changed"):
            remove_tree(dest, hints)
        hints = {**hints, "files": dict(FILES.tree_files(dest, links=True))}
    remove_tree(dest, hints)
    assert not dest.exists() and outside.read_text() == "keep me"
    restore_tree(dest, backup, hints)
    assert plain_link_text(os.readlink(dest / "python")) == str(outside)
    assert outside.read_text() == "keep me"


def test_place_refuses_a_link_in_the_source(tmp_path: Path) -> None:
    _needs_links(tmp_path)
    src = _skill(tmp_path / "src")
    os.symlink(tmp_path, src / "loop", target_is_directory=True)
    with pytest.raises(InvalidInputError, match="symbolic link inside a skill folder"):
        place_tree(tmp_path / "skills" / "s", TreeSpec(source=src, mode=InstallMode.COPY))
    assert not (tmp_path / "skills" / "s").exists()
