from __future__ import annotations

import re

from setmyvibe.contracts import CodecError, Position
from setmyvibe.shared.engine.hashing import MISSING, Missing

_BOM = chr(0xFEFF)


def _begin(key: str) -> str:
    return f"<!-- setmyvibe:begin {key} -->"


def _end(key: str) -> str:
    return f"<!-- setmyvibe:end {key} -->"


class MarkdownDocument:
    def __init__(self, source: str, *, bom: bool) -> None:
        self._source = source
        self._bom = bom

    @classmethod
    def parse(cls, data: bytes) -> MarkdownDocument:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise CodecError(f"not valid UTF-8: {exc}") from exc
        bom = text.startswith(_BOM)
        return cls(text[1:] if bom else text, bom=bom)

    def render(self) -> bytes:
        return ((_BOM if self._bom else "") + self._source).encode("utf-8")

    def is_empty(self) -> bool:
        return not self._source.strip()

    @property
    def _nl(self) -> str:
        return "\r\n" if "\r\n" in self._source else "\n"

    def _marker_lines(self, marker: str) -> list[tuple[int, int]]:
        """Return (start, end) offsets, end excluding the newline, of each line equal to marker."""
        found: list[tuple[int, int]] = []
        for match in re.finditer(r"^([^\r\n]*)", self._source, re.MULTILINE):
            if match.group(1).strip() == marker:
                found.append((match.start(), match.end()))
        return found

    def _span(self, key: str) -> tuple[int, int, int, int] | None:
        """Return (block_start, content_start, content_end, block_end)."""
        begins = self._marker_lines(_begin(key))
        ends = self._marker_lines(_end(key))
        if not begins and not ends:
            return None
        if len(begins) != 1 or len(ends) != 1 or ends[0][0] < begins[0][1]:
            raise CodecError(f"unbalanced or duplicate SetMyVibe markers for {key}")
        block_start = begins[0][0]
        content_start = begins[0][1]
        while self._source.startswith(("\r\n", "\n"), content_start):
            content_start += 2 if self._source.startswith("\r\n", content_start) else 1
            break
        content_end = ends[0][0]
        block_end = ends[0][1]
        if self._source.startswith("\r\n", block_end):
            block_end += 2
        elif self._source.startswith("\n", block_end):
            block_end += 1
        return block_start, content_start, content_end, block_end

    def get_block(self, key: str) -> str | Missing:
        span = self._span(key)
        if span is None:
            return MISSING
        _, content_start, content_end, _ = span
        text = self._source[content_start:content_end]
        for nl in ("\r\n", "\n"):
            if text.endswith(nl):
                text = text[: -len(nl)]
                break
        return text

    def set_block(self, key: str, content: str, position: Position = Position.END) -> str:
        nl = self._nl
        body = content.replace("\r\n", "\n").rstrip("\n").replace("\n", nl)
        span = self._span(key)
        if span is not None:
            _, content_start, content_end, _ = span
            self._source = self._source[:content_start] + body + nl + self._source[content_end:]
            return ""
        block = _begin(key) + nl + body + nl + _end(key) + nl
        text = self._source
        if position is Position.END:
            if not text:
                separator = ""
            elif text.endswith(nl):
                separator = nl
            else:
                separator = nl + nl
            self._source = text + separator + block
            return separator
        separator = nl if text else ""
        self._source = block + separator + text
        return separator

    def delete_block(self, key: str, separator: str) -> None:
        span = self._span(key)
        if span is None:
            return
        block_start, _, _, block_end = span
        text = self._source
        if block_start == 0:
            tail = text[block_end:]
            if separator and tail.startswith(separator):
                block_end += len(separator)
            self._source = text[block_end:]
            return
        if separator and text[:block_start].endswith(separator):
            block_start -= len(separator)
        self._source = text[:block_start] + text[block_end:]
