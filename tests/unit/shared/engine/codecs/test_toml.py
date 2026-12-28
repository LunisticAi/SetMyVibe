from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import CodecError
from setmyvibe.shared.engine.codecs.toml import TomlDocument
from setmyvibe.shared.engine.hashing import MISSING
from tests.unit.shared.engine.codecs.helpers import fixture_files, fixture_ids

SERVER = {"command": "x", "args": ["a", "b"], "env": {"K": "v"}}


@pytest.mark.parametrize("path", fixture_files("toml"), ids=fixture_ids("toml"))
def test_round_trip(path: Path) -> None:
    data = path.read_bytes()
    assert TomlDocument.parse(data).render() == data


@pytest.mark.parametrize("path", fixture_files("toml"), ids=fixture_ids("toml"))
def test_set_table_then_delete_restores_bytes(path: Path) -> None:
    data = path.read_bytes()
    doc = TomlDocument.parse(data)
    created = doc.set(("mcp_servers", "memorykit"), SERVER)
    assert doc.get(("mcp_servers", "memorykit")) == SERVER
    assert TomlDocument.parse(doc.render()).get(("mcp_servers", "memorykit")) == SERVER
    doc.delete(("mcp_servers", "memorykit"), prune=created)
    assert doc.render() == data


@pytest.mark.parametrize("path", fixture_files("toml"), ids=fixture_ids("toml"))
def test_set_scalar_then_delete_restores_bytes(path: Path) -> None:
    data = path.read_bytes()
    doc = TomlDocument.parse(data)
    created = doc.set(("smv_key",), "value")
    assert doc.get(("smv_key",)) == "value"
    doc.delete(("smv_key",), prune=created)
    assert doc.render() == data


@pytest.mark.parametrize("path", fixture_files("toml"), ids=fixture_ids("toml"))
def test_nested_scalar_in_missing_table_restores_bytes(path: Path) -> None:
    data = path.read_bytes()
    doc = TomlDocument.parse(data)
    created = doc.set(("smv", "inner", "k"), 5)
    assert doc.get(("smv", "inner", "k")) == 5
    doc.delete(("smv", "inner", "k"), prune=created)
    assert doc.render() == data


def test_new_server_renders_dotted_header() -> None:
    doc = TomlDocument.parse(Path(__file__).parent.joinpath("data/toml/codex_config.toml").read_bytes())
    doc.set(("mcp_servers", "memorykit"), {"command": "g"})
    text = doc.render().decode()
    assert "[mcp_servers.memorykit]" in text
    assert "\n[mcp_servers]\n" not in text


def test_new_server_text_is_exact() -> None:
    doc = TomlDocument.parse(b'model = "x"\n')
    doc.set(("mcp_servers", "smv"), {"command": "c", "args": ["a"]})
    assert doc.render() == b'model = "x"\n\n[mcp_servers.smv]\ncommand = "c"\nargs = ["a"]\n'


def test_set_scalar_in_place_keeps_comment() -> None:
    doc = TomlDocument.parse(b'model = "gpt-5" # default model\n')
    doc.set(("model",), "gpt-6")
    assert doc.render() == b'model = "gpt-6" # default model\n'


def test_list_add_remove_inverse() -> None:
    for text in (b'tags = ["a"]\n', b'tags = ["a", "b"]\n'):
        doc = TomlDocument.parse(text)
        assert doc.list_add(("tags",), "c") == ()
        assert doc.get(("tags",)) == [*doc.get(("tags",))[:-1], "c"]  # type: ignore[index]
        doc.list_remove(("tags",), "c")
        assert doc.render() == text


def test_list_created_and_pruned() -> None:
    doc = TomlDocument.parse(b'model = "x"\n')
    created = doc.list_add(("smv", "tags"), "a")
    assert doc.get(("smv", "tags")) == ["a"]
    doc.list_remove(("smv", "tags"), "a", prune=created)
    assert doc.render() == b'model = "x"\n'


def test_invalid_toml_raises() -> None:
    with pytest.raises(CodecError):
        TomlDocument.parse(b"a = = 1")


def test_get_missing() -> None:
    assert TomlDocument.parse(b"a = 1\n").get(("b",)) is MISSING


def test_set_through_scalar_raises() -> None:
    with pytest.raises(CodecError):
        TomlDocument.parse(b"a = 1\n").set(("a", "b"), 1)


def test_crlf_new_table_uses_crlf() -> None:
    doc = TomlDocument.parse(b"a = 1\r\n")
    doc.set(("t", "x"), {"k": 1})
    assert b"\n" not in doc.render().replace(b"\r\n", b"")


def test_scalar_into_existing_table_round_trip() -> None:
    data = b"[a]\nk = 1\n\n[b]\nj = 2\n"
    doc = TomlDocument.parse(data)
    created = doc.set(("a", "new"), "v")
    assert doc.render() == b'[a]\nk = 1\nnew = "v"\n\n[b]\nj = 2\n'
    doc.delete(("a", "new"), prune=created)
    assert doc.render() == data
