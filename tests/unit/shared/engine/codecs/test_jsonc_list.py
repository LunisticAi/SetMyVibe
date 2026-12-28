from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import CodecError
from setmyvibe.shared.engine.codecs.jsonc import JsonDocument
from tests.unit.shared.engine.codecs.helpers import fixture_files, fixture_ids


@pytest.mark.parametrize("path", fixture_files("jsonc"), ids=fixture_ids("jsonc"))
def test_list_add_then_remove_restores_bytes(path: Path) -> None:
    data = path.read_bytes()
    doc = JsonDocument.parse(data)
    created = doc.list_add(("smv", "items"), {"k": "v"})
    assert created == (("smv",), ("smv", "items"))
    assert JsonDocument.parse(doc.render()).get(("smv", "items")) == [{"k": "v"}]
    doc.list_remove(("smv", "items"), {"k": "v"}, prune=created)
    assert doc.render() == data


def test_list_add_to_existing_list_then_remove() -> None:
    for text in (b'{"l": [1, 2]}', b'{\n  "l": [\n    1,\n    2\n  ]\n}\n', b'{\n  "l": [\n    1,\n    2,\n  ],\n}\n'):
        doc = JsonDocument.parse(text)
        assert doc.list_add(("l",), 3) == ()
        assert JsonDocument.parse(doc.render()).get(("l",)) == [1, 2, 3]
        doc.list_remove(("l",), 3)
        assert doc.render() == text


def test_list_add_is_idempotent() -> None:
    doc = JsonDocument.parse(b'{"l": ["a"]}')
    assert doc.list_add(("l",), "a") == ()
    assert doc.render() == b'{"l": ["a"]}'


def test_list_remove_missing_item_is_noop() -> None:
    data = b'{"l": ["a"]}'
    doc = JsonDocument.parse(data)
    doc.list_remove(("l",), "zzz")
    doc.list_remove(("nolist",), "zzz")
    assert doc.render() == data


def test_list_in_missing_parent_is_created_and_pruned() -> None:
    doc = JsonDocument.parse(b"{}\n")
    created = doc.list_add(("hooks", "Stop"), {"c": 1})
    doc.list_remove(("hooks", "Stop"), {"c": 1}, prune=created)
    assert doc.render() == b"{}\n"


def test_list_op_on_non_list_raises() -> None:
    doc = JsonDocument.parse(b'{"l": 1}')
    with pytest.raises(CodecError):
        doc.list_add(("l",), 1)
    with pytest.raises(CodecError):
        doc.list_remove(("l",), 1)
