from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import CodecError, Edit, Location, Operation, Strategy
from setmyvibe.domains.configuration.engine.file_render import render_edits
from tests.unit.shared.engine.codecs.helpers import fixture_files, fixture_ids


def _edit(
    path: Path, op: Operation, selector: tuple[str | int, ...] = (), value: object = None, **hints: object
) -> Edit:
    return Edit(
        location=Location(strategy=Strategy.FILE, path=path, selector=selector),
        operation=op,
        value=value,  # type: ignore[arg-type]
        hints=hints,  # type: ignore[arg-type]
    )


def test_set_on_absent_file_creates_document_json() -> None:
    path = Path("/x/c.json")
    result = render_edits(path, None, [_edit(path, Operation.SET, ("a", "b"), 1)])
    assert result.new == b'{\n  "a": {\n    "b": 1\n  }\n}\n'
    assert result.hints[0] == {"created_file": True, "created": [["a"]]}


def test_set_on_absent_file_creates_document_toml() -> None:
    path = Path("/x/c.toml")
    result = render_edits(path, None, [_edit(path, Operation.SET, ("mcp_servers", "s"), {"command": "x"})])
    assert result.new == b'[mcp_servers.s]\ncommand = "x"\n'


@pytest.mark.parametrize("fixture", fixture_files("jsonc"), ids=fixture_ids("jsonc"))
def test_set_then_inverse_restores_bytes(fixture: Path) -> None:
    path = Path("/x") / fixture.name
    prior = fixture.read_bytes()
    first = render_edits(path, prior, [_edit(path, Operation.SET, ("smv", "x"), {"k": [1]})])
    assert first.new is not None
    back = render_edits(path, first.new, [_edit(path, Operation.DELETE, ("smv", "x"), **first.hints[0])])
    assert back.new == prior


def test_created_file_is_deleted_when_empty() -> None:
    path = Path("/x/c.json")
    first = render_edits(path, None, [_edit(path, Operation.SET, ("a", "b"), 1)])
    back = render_edits(path, first.new, [_edit(path, Operation.DELETE, ("a", "b"), **first.hints[0])])
    assert back.new is None


def test_file_kept_when_other_members_remain() -> None:
    path = Path("/x/c.json")
    first = render_edits(path, None, [_edit(path, Operation.SET, ("a",), 1)])
    assert first.new is not None
    other = render_edits(path, first.new, [_edit(path, Operation.SET, ("b",), 2)])
    assert other.new is not None
    back = render_edits(path, other.new, [_edit(path, Operation.DELETE, ("a",), **first.hints[0])])
    assert back.new is not None and b'"b": 2' in back.new


def test_block_set_and_delete() -> None:
    path = Path("/x/AGENTS.md")
    sel = ("block", "me/policy")
    first = render_edits(path, b"hello\n", [_edit(path, Operation.BLOCK_SET, sel, "Rule.", position="end")])
    assert first.new is not None and b"setmyvibe:begin me/policy" in first.new
    back = render_edits(path, first.new, [_edit(path, Operation.BLOCK_DELETE, sel, **first.hints[0])])
    assert back.new == b"hello\n"


def test_block_delete_of_created_file_removes_it() -> None:
    path = Path("/x/AGENTS.md")
    sel = ("block", "me/policy")
    first = render_edits(path, None, [_edit(path, Operation.BLOCK_SET, sel, "Rule.")])
    back = render_edits(path, first.new, [_edit(path, Operation.BLOCK_DELETE, sel, **first.hints[0])])
    assert back.new is None


def test_write_file_must_be_alone() -> None:
    path = Path("/x/h.py")
    with pytest.raises(CodecError):
        render_edits(
            path, None, [_edit(path, Operation.WRITE_FILE, (), b"x"), _edit(path, Operation.WRITE_FILE, (), b"y")]
        )
    assert render_edits(path, None, [_edit(path, Operation.WRITE_FILE, (), b"x")]).new == b"x"
    assert render_edits(path, b"x", [_edit(path, Operation.DELETE_FILE)]).new is None


def test_operation_family_must_match_codec() -> None:
    with pytest.raises(CodecError):
        render_edits(Path("/x/a.md"), b"", [_edit(Path("/x/a.md"), Operation.SET, ("a",), 1)])
    with pytest.raises(CodecError):
        render_edits(Path("/x/a.json"), b"{}", [_edit(Path("/x/a.json"), Operation.BLOCK_SET, ("block", "a/b"), "x")])


def test_list_add_hints_hold_item() -> None:
    path = Path("/x/h.json")
    result = render_edits(path, b"{}\n", [_edit(path, Operation.LIST_ADD, ("hooks", "Stop"), {"c": 1})])
    assert result.hints[0]["item"] == {"c": 1}
    assert result.hints[0]["created"] == [["hooks"], ["hooks", "Stop"]]


def test_removal_on_absent_file_stays_absent() -> None:
    path = Path("/x/c.json")
    assert render_edits(path, None, [_edit(path, Operation.DELETE, ("a",))]).new is None
