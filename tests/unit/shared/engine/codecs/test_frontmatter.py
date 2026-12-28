from __future__ import annotations

import pytest

from setmyvibe.contracts import CodecError
from setmyvibe.shared.engine.codecs.frontmatter import render_frontmatter, split_frontmatter


@pytest.mark.parametrize(
    "data",
    [b"---\n: [\n---\n", b"---\n- a\n---\n", b"---\nname: a\n", bytes([0xFF, 0xFE])],
    ids=["broken-yaml", "not-a-mapping", "not-closed", "not-utf-8"],
)
def test_split_refuses(data: bytes) -> None:
    with pytest.raises(CodecError):
        split_frontmatter(data)


def test_split_reads_fields() -> None:
    split = split_frontmatter(b"---\nname: a\n---\nbody\n")
    assert split.fields == {"name": "a"} and split.body == b"body\n" and split.newline == "\n"
    assert split_frontmatter(b"---\n---\n").fields == {}


def test_split_keeps_body_bytes() -> None:
    body = b"line  \r\n\r\n---\r\nlast "
    split = split_frontmatter(b"---\r\nname: a\r\n---\r\n" + body)
    assert split.body == body and split.newline == "\r\n"


def test_split_without_frontmatter() -> None:
    data = b"# Title\n"
    split = split_frontmatter(data)
    assert split.fields is None and split.body == data


def test_split_drops_bom() -> None:
    split = split_frontmatter((chr(0xFEFF) + "---\nname: a\n---\nb").encode())
    assert split.fields == {"name": "a"} and split.body == b"b"


def test_split_without_frontmatter_drops_bom() -> None:
    # The byte order mark starts the file, so a frontmatter block rendered in front of the body must not follow it.
    split = split_frontmatter((chr(0xFEFF) + "# Title\n").encode())
    assert split.fields is None and split.body == b"# Title\n"
    assert render_frontmatter({"name": "a"}, split.body, split.newline) == b"---\nname: a\n---\n# Title\n"


def test_render_then_split_gives_the_fields_and_body() -> None:
    split = split_frontmatter(render_frontmatter({"name": "a", "description": "é: x"}, b"body", "\n"))
    assert split.fields == {"name": "a", "description": "é: x"} and split.body == b"body"


def test_render_keeps_crlf() -> None:
    assert render_frontmatter({"name": "a"}, b"b", "\r\n") == b"---\r\nname: a\r\n---\r\nb"


def test_render_keeps_key_order() -> None:
    assert render_frontmatter({"z": 1, "a": 2}, b"", "\n") == b"---\nz: 1\na: 2\n---\n"
