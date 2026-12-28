from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import cast

import yaml

from setmyvibe.contracts import CodecError, JsonValue


@dataclass(frozen=True, slots=True)
class FrontmatterSplit:
    fields: dict[str, JsonValue] | None  # None: the file has no frontmatter block
    body: bytes  # the bytes after the closing line, unchanged
    newline: str  # "\r\n" when the opening line ends with it, else "\n"


def split_frontmatter(data: bytes) -> FrontmatterSplit:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CodecError(f"SKILL.md is not UTF-8: {exc}") from exc
    text = text.removeprefix(chr(0xFEFF))
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        newline = "\r\n" if text.split("\n", 1)[0].endswith("\r") else "\n"
        # The byte order mark starts the file, not the body: a block rendered in front of the body goes before it.
        return FrontmatterSplit(None, text.encode("utf-8"), newline)
    newline = "\r\n" if lines[0].endswith("\r\n") else "\n"
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            try:
                loaded = yaml.safe_load("".join(lines[1:index]))
            except yaml.YAMLError as exc:
                raise CodecError(f"invalid frontmatter: {exc}") from exc
            if loaded is None:
                loaded = {}
            if not isinstance(loaded, dict):
                raise CodecError("frontmatter must be a mapping")
            body = "".join(lines[index + 1 :]).encode("utf-8")
            return FrontmatterSplit(cast(dict[str, JsonValue], loaded), body, newline)
    raise CodecError("frontmatter is not closed")


def render_frontmatter(fields: Mapping[str, JsonValue], body: bytes, newline: str) -> bytes:
    dumped = yaml.safe_dump(  # pyright: ignore[reportUnknownMemberType]
        dict(fields), sort_keys=False, allow_unicode=True, width=1_000_000
    )
    block = "---\n" + dumped + "---\n"
    return block.replace("\n", newline).encode("utf-8") + body
