from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import CodecError
from setmyvibe.shared.engine.codecs.jsonc import JsonDocument
from setmyvibe.shared.engine.hashing import MISSING
from tests.unit.shared.engine.codecs.helpers import fixture_files, fixture_ids


@pytest.mark.parametrize("path", fixture_files("jsonc"), ids=fixture_ids("jsonc"))
def test_round_trip(path: Path) -> None:
    data = path.read_bytes()
    assert JsonDocument.parse(data).render() == data


def test_get_values() -> None:
    doc = JsonDocument.parse(b'{"a": {"b": [1, "x", null, true]}, "c": 2.5}')
    assert doc.get(("a", "b")) == [1, "x", None, True]
    assert doc.get(("a", "b", 1)) == "x"
    assert doc.get(("c",)) == 2.5
    assert doc.get(("missing",)) is MISSING
    assert doc.get(("a", "zzz")) is MISSING


def test_bom_is_kept() -> None:
    data = chr(0xFEFF).encode() + b'{"a": 1}'
    assert JsonDocument.parse(data).render() == data
    assert JsonDocument.parse(data).get(("a",)) == 1


def test_non_object_root_raises() -> None:
    with pytest.raises(CodecError):
        JsonDocument.parse(b"[1, 2]")


def test_syntax_error_has_position() -> None:
    with pytest.raises(CodecError, match=r"line 2, column"):
        JsonDocument.parse(b'{\n  "a" 1\n}')


def test_duplicate_keys_raise() -> None:
    with pytest.raises(CodecError, match="duplicate"):
        JsonDocument.parse(b'{"a": 1, "a": 2}')


def test_invalid_utf8_raises() -> None:
    with pytest.raises(CodecError):
        JsonDocument.parse(b'{"a": "\xff"}')


def test_is_empty() -> None:
    assert JsonDocument.parse(b"{}").is_empty()
    assert JsonDocument.parse(b"").is_empty()
    assert not JsonDocument.parse(b'{"a": 1}').is_empty()
