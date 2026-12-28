from __future__ import annotations

import pytest

from setmyvibe.contracts import CodecError, Position
from setmyvibe.shared.engine.codecs.markdown import MarkdownDocument
from setmyvibe.shared.engine.hashing import MISSING

KEY = "memorykit/policy"
TEXTS = [b"", b"a\n", b"a", b"a\r\nb\r\n", b"# Title\n\nBody\n\n"]


@pytest.mark.parametrize("text", TEXTS)
def test_insert_end_then_delete_restores(text: bytes) -> None:
    doc = MarkdownDocument.parse(text)
    separator = doc.set_block(KEY, "Rule one.\nRule two.", Position.END)
    assert str(doc.get_block(KEY)).replace("\r\n", "\n") == "Rule one.\nRule two."
    doc.delete_block(KEY, separator)
    assert doc.render() == text


@pytest.mark.parametrize("text", TEXTS)
def test_insert_start_then_delete_restores(text: bytes) -> None:
    doc = MarkdownDocument.parse(text)
    separator = doc.set_block(KEY, "Rule.", Position.START)
    assert doc.render().startswith(b"<!-- setmyvibe:begin")
    doc.delete_block(KEY, separator)
    assert doc.render() == text


def test_replace_changes_only_block() -> None:
    doc = MarkdownDocument.parse(b"top\n")
    sep = doc.set_block(KEY, "old")
    before = doc.render()
    assert doc.set_block(KEY, "new") == ""
    assert doc.render() == before.replace(b"old", b"new")
    doc.delete_block(KEY, sep)
    assert doc.render() == b"top\n"


def test_text_outside_markers_unchanged() -> None:
    doc = MarkdownDocument.parse(b"before\n\nafter\n")
    doc.set_block(KEY, "x", Position.END)
    assert doc.render().startswith(b"before\n\nafter\n")


def test_duplicate_markers_raise() -> None:
    doc = MarkdownDocument.parse(b"x\n")
    doc.set_block(KEY, "a")
    data = doc.render()
    with pytest.raises(CodecError):
        MarkdownDocument.parse(data + data).get_block(KEY)


def test_unbalanced_markers_raise() -> None:
    with pytest.raises(CodecError):
        MarkdownDocument.parse(b"<!-- setmyvibe:begin memorykit/policy -->\nx\n").get_block(KEY)


def test_bom_kept() -> None:
    data = chr(0xFEFF).encode() + b"abc\n"
    doc = MarkdownDocument.parse(data)
    assert doc.render() == data
    sep = doc.set_block(KEY, "x")
    doc.delete_block(KEY, sep)
    assert doc.render() == data


def test_missing_block_and_is_empty() -> None:
    doc = MarkdownDocument.parse(b"  \n")
    assert doc.get_block(KEY) is MISSING
    assert doc.is_empty()
    doc.delete_block(KEY, "")


def test_crlf_block_uses_crlf() -> None:
    doc = MarkdownDocument.parse(b"a\r\n")
    doc.set_block(KEY, "x\ny")
    assert b"\n" not in doc.render().replace(b"\r\n", b"")
