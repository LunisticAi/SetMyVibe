from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from setmyvibe.contracts import CodecError
from setmyvibe.shared.engine.codecs.base import Document
from setmyvibe.shared.engine.codecs.jsonc import JsonDocument
from setmyvibe.shared.engine.codecs.markdown import MarkdownDocument
from setmyvibe.shared.engine.codecs.toml import TomlDocument


def codec_for(path: Path) -> Callable[[bytes], Document | MarkdownDocument]:
    suffix = path.suffix.lower()
    if suffix in (".json", ".jsonc"):
        return JsonDocument.parse
    if suffix == ".toml":
        return TomlDocument.parse
    if suffix == ".md":
        return MarkdownDocument.parse
    raise CodecError(f"no codec for {path.name}")
