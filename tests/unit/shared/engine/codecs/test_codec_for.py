from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import CodecError
from setmyvibe.shared.engine.codecs import codec_for
from setmyvibe.shared.engine.codecs.jsonc import JsonDocument
from setmyvibe.shared.engine.codecs.markdown import MarkdownDocument
from setmyvibe.shared.engine.codecs.toml import TomlDocument


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("a.json", JsonDocument),
        ("a.jsonc", JsonDocument),
        ("a.toml", TomlDocument),
        ("a.md", MarkdownDocument),
    ],
)
def test_suffix_selects_codec(name: str, kind: type) -> None:
    assert isinstance(codec_for(Path(name))(b""), kind)


def test_unknown_suffix_raises() -> None:
    with pytest.raises(CodecError):
        codec_for(Path("a.txt"))
