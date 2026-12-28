from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import InstallMode, Location, Operation, Services, Strategy, TreeSpec
from setmyvibe.domains.configuration.operations.observe import desired_hash_of, observe_location
from setmyvibe.integrations.filesystem import Filesystem
from setmyvibe.integrations.skill_folders import SkillFolders
from setmyvibe.shared.engine.hashing import content_hash


def _loc(path: Path, strategy: Strategy = Strategy.FILE, selector: tuple[str | int, ...] = ()) -> Location:
    return Location(strategy=strategy, path=path, selector=selector)


def test_file_set_present_and_absent(tmp_path: Path, services: Services) -> None:
    path = tmp_path / "c.json"
    assert not observe_location(_loc(path, selector=("a",)), Operation.SET, services=services).present
    path.write_text('{"a": {"b": 1}}')
    observed = observe_location(_loc(path, selector=("a",)), Operation.SET, services=services)
    assert observed.present and observed.value == {"b": 1} and observed.hash == content_hash({"b": 1})
    assert observed.file_hash is not None
    assert not observe_location(_loc(path, selector=("zzz",)), Operation.SET, services=services).present


def test_list_item(tmp_path: Path, services: Services) -> None:
    path = tmp_path / "c.json"
    path.write_text('{"l": [1, {"a": 2}]}')
    assert observe_location(_loc(path, selector=("l",)), Operation.LIST_ADD, {"a": 2}, services=services).present
    assert not observe_location(_loc(path, selector=("l",)), Operation.LIST_ADD, 3, services=services).present
    assert not observe_location(_loc(path, selector=("nolist",)), Operation.LIST_ADD, 3, services=services).present


def test_block(tmp_path: Path, services: Services) -> None:
    path = tmp_path / "AGENTS.md"
    path.write_text("x\n\n<!-- setmyvibe:begin o/i -->\nRule\n<!-- setmyvibe:end o/i -->\n")
    observed = observe_location(_loc(path, selector=("block", "o/i")), Operation.BLOCK_SET, "Rule", services=services)
    assert observed.present and observed.value == "Rule"
    assert observed.hash == desired_hash_of(Operation.BLOCK_SET, "Rule", services)
    assert not observe_location(
        _loc(path, selector=("block", "o/zzz")), Operation.BLOCK_SET, "x", services=services
    ).present


def test_write_file(tmp_path: Path, services: Services) -> None:
    path = tmp_path / "h.py"
    assert not observe_location(_loc(path), Operation.WRITE_FILE, b"x", services=services).present
    path.write_bytes(b"x")
    observed = observe_location(_loc(path), Operation.WRITE_FILE, b"x", services=services)
    assert observed.present and observed.hash == desired_hash_of(Operation.WRITE_FILE, b"x", services)


def test_tree(tmp_path: Path, services: Services) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "SKILL.md").write_text("x")
    dest = tmp_path / "dest"
    loc = _loc(dest, Strategy.TREE)
    assert not observe_location(loc, Operation.PLACE_TREE, services=services).present
    spec = TreeSpec(source=src, mode=InstallMode.COPY)
    import shutil

    shutil.copytree(src, dest)
    assert observe_location(loc, Operation.PLACE_TREE, spec, services=services).hash == desired_hash_of(
        Operation.PLACE_TREE, spec, services
    )


def test_cli_reads_json_file(tmp_path: Path, services: Services) -> None:
    path = tmp_path / ".claude.json"
    path.write_text('{"mcpServers": {"s": {"command": "x"}}}')
    observed = observe_location(_loc(path, Strategy.CLI, ("mcpServers", "s")), Operation.CLI_SET, services=services)
    assert observed.present and observed.value == {"command": "x"} and observed.file_hash is None


def test_unparsable_file_reports_error(tmp_path: Path, services: Services) -> None:
    path = tmp_path / "c.json"
    path.write_text("{ nope")
    observed = observe_location(_loc(path, selector=("a",)), Operation.SET, services=services)
    assert not observed.present and observed.error is not None and "does not parse" in observed.error


@pytest.mark.needs_links
def test_tree_observation_uses_spec_store(tmp_path: Path, services: Services) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "SKILL.md").write_text("x")
    spec = TreeSpec(source=src, mode=InstallMode.SYMLINK, store=tmp_path / "store" / "k")
    dest = tmp_path / "dest"
    SkillFolders(Filesystem()).place(dest, spec)
    observed = observe_location(_loc(dest, Strategy.TREE), Operation.PLACE_TREE, spec, services=services)
    assert observed.hash == desired_hash_of(Operation.PLACE_TREE, spec, services)
