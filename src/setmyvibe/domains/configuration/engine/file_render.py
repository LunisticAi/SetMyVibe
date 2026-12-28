from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from setmyvibe.contracts import CodecError, Edit, JsonValue, Operation, Position, Selector
from setmyvibe.shared.engine.codecs import codec_for
from setmyvibe.shared.engine.codecs.base import Document
from setmyvibe.shared.engine.codecs.markdown import MarkdownDocument

_DOCUMENT_OPS = {
    Operation.SET,
    Operation.SET_DEFAULT,
    Operation.DELETE,
    Operation.LIST_ADD,
    Operation.LIST_REMOVE,
}
_BLOCK_OPS = {Operation.BLOCK_SET, Operation.BLOCK_DELETE}
_REMOVALS = {Operation.DELETE, Operation.LIST_REMOVE, Operation.BLOCK_DELETE}


@dataclass(frozen=True, slots=True)
class FileRender:
    new: bytes | None
    hints: tuple[dict[str, JsonValue], ...]


def _prune(edit: Edit) -> tuple[Selector, ...]:
    created = edit.hints.get("created", [])
    if not isinstance(created, list):
        return ()
    return tuple(tuple(cast(list[str | int], item)) for item in created if isinstance(item, list))


def _created(selectors: Sequence[Selector]) -> JsonValue:
    return [list(s) for s in selectors]


def render_edits(path: Path, prior: bytes | None, edits: Sequence[Edit]) -> FileRender:
    if not edits:
        return FileRender(new=prior, hints=())
    first = edits[0].operation
    if first is Operation.WRITE_FILE or first is Operation.DELETE_FILE:
        if len(edits) != 1:
            raise CodecError(f"{path}: {first.value} must be the only edit for a file")
        if first is Operation.DELETE_FILE:
            return FileRender(new=None, hints=({},))
        content = edits[0].value
        if not isinstance(content, bytes):
            raise CodecError(f"{path}: write-file needs bytes")
        return FileRender(new=content, hints=({"created_file": prior is None},))
    parsed = codec_for(path)(prior or b"")
    is_markdown = isinstance(parsed, MarkdownDocument)
    created_file = prior is None
    blank_prior = (
        prior.decode("utf-8", "replace") if prior is not None and not prior.strip(b"\xef\xbb\xbf \t\r\n") else None
    )
    hints: list[dict[str, JsonValue]] = []
    removal_of_created = False
    for edit in edits:
        op = edit.operation
        if op in _BLOCK_OPS and not is_markdown:
            raise CodecError(f"{path}: {op.value} needs a Markdown file")
        if op in _DOCUMENT_OPS and is_markdown:
            raise CodecError(f"{path}: {op.value} cannot edit a Markdown file")
        hint: dict[str, JsonValue] = {"created_file": created_file}
        if blank_prior is not None and not is_markdown:
            hint["blank"] = blank_prior
        selector = edit.location.selector
        if isinstance(parsed, MarkdownDocument):
            key = str(selector[1]) if len(selector) == 2 else ""
            if op is Operation.BLOCK_SET:
                position = Position(str(edit.hints.get("position", "end")))
                hint["separator"] = parsed.set_block(key, str(edit.value), position)
            elif op is Operation.BLOCK_DELETE:
                parsed.delete_block(key, str(edit.hints.get("separator", "")))
            else:
                raise CodecError(f"{path}: unsupported operation {op.value}")
        else:
            doc: Document = parsed
            value = cast(JsonValue, edit.value)
            if op is Operation.SET:
                hint["created"] = _created(doc.set(selector, value))
            elif op is Operation.SET_DEFAULT:
                hint["created"] = _created(doc.set_default(selector, value))
            elif op is Operation.DELETE:
                doc.delete(selector, prune=_prune(edit))
            elif op is Operation.LIST_ADD:
                hint["created"] = _created(doc.list_add(selector, value))
                hint["item"] = value
            elif op is Operation.LIST_REMOVE:
                doc.list_remove(selector, value, prune=_prune(edit))
            else:
                raise CodecError(f"{path}: unsupported operation {op.value}")
        if op in _REMOVALS and edit.hints.get("created_file") is True:
            removal_of_created = True
        hints.append(hint)
    if prior is None and all(e.operation in _REMOVALS for e in edits):
        return FileRender(new=None, hints=tuple(hints))
    empty = parsed.is_empty()
    if removal_of_created and empty:
        return FileRender(new=None, hints=tuple(hints))
    blank = next((e.hints["blank"] for e in edits if e.operation in _REMOVALS and "blank" in e.hints), None)
    if isinstance(blank, str) and empty:
        return FileRender(new=blank.encode("utf-8"), hints=tuple(hints))
    return FileRender(new=parsed.render(), hints=tuple(hints))
