from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import CodecError, JsonValue
from setmyvibe.shared.engine.codecs.jsonc import JsonDocument
from setmyvibe.shared.engine.hashing import MISSING
from tests.unit.shared.engine.codecs.helpers import fixture_files, fixture_ids

VALUE: JsonValue = {"a": [1, 2]}


@pytest.mark.parametrize("path", fixture_files("jsonc"), ids=fixture_ids("jsonc"))
def test_set_then_delete_restores_bytes(path: Path) -> None:
    data = path.read_bytes()
    doc = JsonDocument.parse(data)
    created = doc.set(("setmyvibe_test", "inner"), VALUE)
    assert created == (("setmyvibe_test",),)
    reparsed = JsonDocument.parse(doc.render())
    assert reparsed.get(("setmyvibe_test", "inner")) == VALUE
    doc.delete(("setmyvibe_test", "inner"), prune=created)
    assert doc.render() == data


@pytest.mark.parametrize("path", fixture_files("jsonc"), ids=fixture_ids("jsonc"))
def test_set_top_level_then_delete_restores_bytes(path: Path) -> None:
    data = path.read_bytes()
    doc = JsonDocument.parse(data)
    doc.set(("zzz",), "value")
    assert JsonDocument.parse(doc.render()).get(("zzz",)) == "value"
    doc.delete(("zzz",))
    assert doc.render() == data


def test_set_replaces_existing_value_in_place() -> None:
    data = b'{\n  // keep\n  "a": 1, // after\n  "b": 2\n}\n'
    doc = JsonDocument.parse(data)
    assert doc.set(("a",), 5) == ()
    assert doc.render() == b'{\n  // keep\n  "a": 5, // after\n  "b": 2\n}\n'


def test_set_same_value_is_noop() -> None:
    data = b'{"a": {"b": 1}}'
    doc = JsonDocument.parse(data)
    doc.set(("a", "b"), 1)
    assert doc.render() == data


def test_set_default_keeps_existing() -> None:
    doc = JsonDocument.parse(b'{"version": 2}')
    assert doc.set_default(("version",), 1) == ()
    assert doc.get(("version",)) == 2
    doc.set_default(("other",), 1)
    assert doc.get(("other",)) == 1


def test_comment_only_container_survives() -> None:
    data = b'{\n  "a": {\n    // c\n  }\n}\n'
    doc = JsonDocument.parse(data)
    created = doc.set(("a", "x"), 1)
    assert created == ()
    doc.delete(("a", "x"), prune=created)
    assert doc.render() == data


def test_non_trailing_comma_style_restored() -> None:
    data = b'{\n  "a": 1\n}\n'
    doc = JsonDocument.parse(data)
    doc.set(("b",), 2)
    assert doc.render() == b'{\n  "a": 1,\n  "b": 2\n}\n'
    doc.delete(("b",))
    assert doc.render() == data


def test_set_through_scalar_raises() -> None:
    doc = JsonDocument.parse(b'{"a": 1}')
    with pytest.raises(CodecError):
        doc.set(("a", "b"), 1)


def test_new_value_keeps_file_newline_and_indent() -> None:
    doc = JsonDocument.parse(b'{\r\n\t"a": 1\r\n}\r\n')
    doc.set(("b",), {"c": 1})
    assert doc.render() == b'{\r\n\t"a": 1,\r\n\t"b": {\r\n\t\t"c": 1\r\n\t}\r\n}\r\n'


def test_delete_missing_is_noop() -> None:
    data = b'{"a": 1}'
    doc = JsonDocument.parse(data)
    doc.delete(("zzz",))
    assert doc.render() == data


def test_empty_file_gets_pretty_document() -> None:
    doc = JsonDocument.parse(b"")
    doc.set(("a", "b"), 1)
    assert doc.render() == b'{\n  "a": {\n    "b": 1\n  }\n}\n'
    doc.delete(("a", "b"), prune=(("a",),))
    assert doc.render() == b""
    assert doc.get(("a",)) is MISSING
