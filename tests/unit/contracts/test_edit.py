from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import InstallMode, InvalidInputError, Location, Strategy, TreeSpec


def test_location_key() -> None:
    loc = Location(strategy=Strategy.FILE, path=Path("/a/b.json"), selector=("x", 1))
    assert loc.key() == 'file:/a/b.json:["x",1]'
    assert Location(strategy=Strategy.TREE, path=Path("/t")).key() == "tree:/t:[]"


@pytest.mark.parametrize(
    "paths",
    [("b", "a"), ("a", "a"), ("../x",), ("/x",), ("a/./b",), ("",)],
)
def test_tree_spec_overrides_must_be_sorted_unique_and_relative(paths: tuple[str, ...]) -> None:
    with pytest.raises(InvalidInputError):
        TreeSpec(source=Path("/s"), mode=InstallMode.COPY, overrides=tuple((p, b"x") for p in paths))


def test_tree_spec_cannot_delete_skill_md() -> None:
    with pytest.raises(InvalidInputError):
        TreeSpec(source=Path("/s"), mode=InstallMode.COPY, overrides=(("SKILL.md", None),))
