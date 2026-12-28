from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Never

from setmyvibe.contracts import CodecError, JsonValue, Selector
from setmyvibe.shared.engine.hashing import MISSING, Missing, canonical_json

_BOM = chr(0xFEFF)


@dataclass(frozen=True, slots=True)
class _Tok:
    kind: str
    start: int
    end: int
    value: JsonValue = None


@dataclass(frozen=True, slots=True)
class _Elem:
    start: int
    value_end: int
    comma: _Tok | None
    key: str | None
    value: _Node


@dataclass(frozen=True, slots=True)
class _Node:
    kind: str
    start: int
    end: int
    opening: _Tok | None = None
    closing: _Tok | None = None
    elems: tuple[_Elem, ...] = ()
    value: JsonValue = None


def _fail(source: str, offset: int, reason: str) -> Never:
    line = source.count("\n", 0, offset) + 1
    column = offset - (source.rfind("\n", 0, offset) + 1) + 1
    raise CodecError(f"line {line}, column {column}: {reason}")


def _tokens(source: str) -> list[_Tok]:
    tokens: list[_Tok] = []
    index = 0
    size = len(source)
    while index < size:
        char = source[index]
        following = source[index + 1] if index + 1 < size else ""
        if char.isspace():
            index += 1
        elif char == "/" and following == "/":
            index += 2
            while index < size and source[index] not in "\r\n":
                index += 1
        elif char == "/" and following == "*":
            end = source.find("*/", index + 2)
            if end < 0:
                _fail(source, index, "unterminated block comment")
            index = end + 2
        elif char in "{}[]:,":
            tokens.append(_Tok(char, index, index + 1))
            index += 1
        elif char == '"':
            start = index
            index += 1
            escaped = False
            closed = False
            while index < size:
                current = source[index]
                index += 1
                if escaped:
                    escaped = False
                elif current == "\\":
                    escaped = True
                elif current == '"':
                    closed = True
                    break
            if not closed:
                _fail(source, start, "unterminated string")
            try:
                value = json.loads(source[start:index])
            except json.JSONDecodeError as exc:
                _fail(source, start, f"invalid string: {exc.msg}")
            tokens.append(_Tok("string", start, index, value))
        else:
            start = index
            while index < size:
                current = source[index]
                nxt = source[index + 1] if index + 1 < size else ""
                if current.isspace() or current in "{}[]:," or (current == "/" and nxt in ("/", "*")):
                    break
                index += 1
            try:
                value = json.loads(source[start:index])
            except json.JSONDecodeError as exc:
                _fail(source, start, f"invalid value: {exc.msg}")
            if isinstance(value, (dict, list, str)):
                _fail(source, start, "invalid value")
            tokens.append(_Tok("scalar", start, index, value))
    return tokens


class _Parser:
    def __init__(self, source: str) -> None:
        self.source = source
        self.tokens = _tokens(source)
        self.index = 0

    def parse(self) -> _Node:
        node = self._value()
        if self.index != len(self.tokens):
            self._error("unexpected content after the root value", self.tokens[self.index])
        return node

    def _peek(self) -> _Tok | None:
        return self.tokens[self.index] if self.index < len(self.tokens) else None

    def _matches(self, kind: str) -> bool:
        token = self._peek()
        return token is not None and token.kind == kind

    def _take(self, kind: str) -> _Tok:
        token = self._peek()
        if token is None or token.kind != kind:
            self._error(f"expected '{kind}'", token)
        self.index += 1
        return token

    def _error(self, reason: str, token: _Tok | None = None) -> Never:
        _fail(self.source, token.start if token is not None else len(self.source), reason)

    def _value(self) -> _Node:
        token = self._peek()
        if token is None:
            self._error("expected a JSON value")
        if token.kind == "{":
            return self._container("{", "}", "object")
        if token.kind == "[":
            return self._container("[", "]", "array")
        if token.kind in ("string", "scalar"):
            self.index += 1
            return _Node(token.kind, token.start, token.end, value=token.value)
        self._error("expected a JSON value", token)

    def _container(self, open_kind: str, close_kind: str, kind: str) -> _Node:
        opening = self._take(open_kind)
        elems: list[_Elem] = []
        keys: set[str] = set()
        while not self._matches(close_kind):
            key: str | None = None
            start_offset = -1
            if kind == "object":
                key_tok = self._take("string")
                assert isinstance(key_tok.value, str)
                key = key_tok.value
                if key in keys:
                    self._error(f"duplicate key {key!r} is unsafe to edit", key_tok)
                keys.add(key)
                self._take(":")
                start_offset = key_tok.start
            value = self._value()
            comma = self._take(",") if self._matches(",") else None
            elems.append(_Elem(start_offset if kind == "object" else value.start, value.end, comma, key, value))
            if comma is None and not self._matches(close_kind):
                self._error(f"expected ',' or '{close_kind}'", self._peek())
        closing = self._take(close_kind)
        return _Node(kind, opening.start, closing.end, opening=opening, closing=closing, elems=tuple(elems))


def _python(node: _Node) -> JsonValue:
    if node.kind == "object":
        return {e.key or "": _python(e.value) for e in node.elems}
    if node.kind == "array":
        return [_python(e.value) for e in node.elems]
    return node.value


def _newline(source: str) -> str:
    return "\r\n" if "\r\n" in source else "\n"


def _line_indent(source: str, offset: int) -> str | None:
    line_start = max(source.rfind("\n", 0, offset), source.rfind("\r", 0, offset)) + 1
    indent = source[line_start:offset]
    return indent if not indent.strip() else None


_INDENT_RE = re.compile(r"^([ \t]+)\S", re.MULTILINE)


def _indent_unit(source: str) -> str:
    match = _INDENT_RE.search(source)
    return match.group(1) if match else "  "


def _render(value: JsonValue, *, indent: str, unit: str, newline: str, compact: bool) -> str:
    if compact:
        return json.dumps(value, ensure_ascii=False, allow_nan=False)
    text = json.dumps(value, ensure_ascii=False, allow_nan=False, indent=unit)
    return text.replace("\n", newline + indent) if "\n" in text else text


def _walk(root: _Node, selector: Selector) -> tuple[_Node, int]:
    node = root
    for position, key in enumerate(selector):
        if node.kind == "object" and isinstance(key, str):
            found = next((e for e in node.elems if e.key == key), None)
            if found is None:
                return node, position
            node = found.value
        elif node.kind == "array" and isinstance(key, int):
            if not 0 <= key < len(node.elems):
                raise CodecError(f"index {key} is out of range at {list(selector[:position])}")
            node = node.elems[key].value
        else:
            raise CodecError(f"cannot select {key!r} through a {node.kind} at {list(selector[:position])}")
    return node, len(selector)


def _insert(source: str, node: _Node, build: Callable[[str, bool], str], unit: str) -> str:
    assert node.opening is not None and node.closing is not None
    newline = _newline(source)
    closing_indent = _line_indent(source, node.closing.start)
    multiline = "\n" in source[node.opening.end : node.closing.start]
    elems = node.elems
    if multiline and closing_indent is not None:
        first_indent = _line_indent(source, elems[0].start) if elems else None
        indent = first_indent or (closing_indent + unit)
        at = node.closing.start - len(closing_indent)
        line = indent + build(indent, False)
        if not elems:
            return source[:at] + line + newline + source[at:]
        last = elems[-1]
        if last.comma is not None:
            return source[:at] + line + "," + newline + source[at:]
        return source[: last.value_end] + "," + source[last.value_end : at] + line + newline + source[at:]
    addition = build("", True)
    if not elems:
        return source[: node.opening.end] + addition + source[node.opening.end :]
    last = elems[-1]
    if last.comma is not None:
        return source[: last.comma.end] + " " + addition + "," + source[last.comma.end :]
    return source[: last.value_end] + ", " + addition + source[last.value_end :]


def _remove(source: str, node: _Node, index: int) -> str:
    elems = node.elems
    target = elems[index]
    end = target.comma.end if target.comma is not None else target.value_end
    indent = _line_indent(source, target.start)
    line_end = len(source)
    for marker in ("\n", "\r"):
        found = source.find(marker, end)
        if found >= 0:
            line_end = min(line_end, found)
    tail = source[end:line_end]
    previous = elems[index - 1] if index > 0 else None
    if indent is not None and not tail.strip():
        start = target.start - len(indent)
        stop = line_end
        if source.startswith("\r\n", stop):
            stop += 2
        elif stop < len(source):
            stop += 1
        out = source[:start] + source[stop:]
        if target.comma is None and previous is not None and previous.comma is not None:
            out = out[: previous.comma.start] + out[previous.comma.end :]
        return out
    is_last = index == len(elems) - 1
    if is_last and index > 0:
        assert previous is not None and previous.comma is not None
        if target.comma is None:
            return source[: previous.comma.start] + source[target.value_end :]
        return source[: previous.comma.end] + source[target.comma.end :]
    if index + 1 < len(elems):
        return source[: target.start] + source[elems[index + 1].start :]
    return source[: target.start] + source[end:]


class JsonDocument:
    def __init__(self, source: str, *, bom: bool, blank: str | None) -> None:
        self._source = source
        self._bom = bom
        self._blank = blank

    @classmethod
    def parse(cls, data: bytes) -> JsonDocument:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise CodecError(f"not valid UTF-8: {exc}") from exc
        bom = text.startswith(_BOM)
        if bom:
            text = text[1:]
        if not text.strip():
            nl = "\r\n" if "\r\n" in text else "\n"
            return cls("{" + nl + "}" + nl, bom=bom, blank=text)
        document = cls(text, bom=bom, blank=None)
        if document._root().kind != "object":
            raise CodecError("the root value must be a JSON object")
        return document

    def _root(self) -> _Node:
        return _Parser(self._source).parse()

    def render(self) -> bytes:
        text = self._blank if self._blank is not None and self.is_empty() else self._source
        return ((_BOM if self._bom else "") + text).encode("utf-8")

    def is_empty(self) -> bool:
        return not self._root().elems

    def get(self, selector: Selector) -> JsonValue | Missing:
        node, used = _walk(self._root(), selector)
        if used != len(selector):
            return MISSING
        return _python(node)

    def _apply(self, source: str) -> None:
        self._source = source
        self._root()

    def set(self, selector: Selector, value: JsonValue) -> tuple[Selector, ...]:
        if not selector:
            raise CodecError("cannot replace the root value")
        source = self._source
        node, used = _walk(self._root(), selector)
        unit = _indent_unit(source)
        newline = _newline(source)
        if used == len(selector):
            if canonical_json(_python(node)) == canonical_json(value):
                return ()
            line = source[: node.start].rsplit("\n", 1)[-1]
            indent = line[: len(line) - len(line.lstrip())]
            rendered = _render(value, indent=indent, unit=unit, newline=newline, compact=False)
            self._apply(source[: node.start] + rendered + source[node.end :])
            return ()
        if node.kind != "object":
            raise CodecError(f"cannot add {selector[used]!r} to a {node.kind}")
        key = selector[used]
        if not isinstance(key, str):
            raise CodecError(f"cannot add index {key} to an object")
        nested: JsonValue = value
        for part in reversed(selector[used + 1 :]):
            if not isinstance(part, str):
                raise CodecError("cannot create a list index")
            nested = {part: nested}
        encoded = json.dumps(key, ensure_ascii=False)

        def build(indent: str, compact: bool) -> str:
            return f"{encoded}: " + _render(nested, indent=indent, unit=unit, newline=newline, compact=compact)

        self._apply(_insert(source, node, build, unit))
        return tuple(tuple(selector[:j]) for j in range(used + 1, len(selector)))

    def set_default(self, selector: Selector, value: JsonValue) -> tuple[Selector, ...]:
        if not isinstance(self.get(selector), Missing):
            return ()
        return self.set(selector, value)

    def _remove_at(self, selector: Selector) -> bool:
        parent, used = _walk(self._root(), selector[:-1])
        if used != len(selector) - 1:
            return False
        key = selector[-1]
        for index, elem in enumerate(parent.elems):
            if (parent.kind == "object" and elem.key == key) or (parent.kind == "array" and index == key):
                self._apply(_remove(self._source, parent, index))
                return True
        return False

    def _prune(self, prune: Sequence[Selector]) -> None:
        for selector in reversed(prune):
            node, used = _walk(self._root(), selector)
            if used != len(selector) or node.kind not in ("object", "array"):
                continue
            assert node.opening is not None and node.closing is not None
            if not self._source[node.opening.end : node.closing.start].strip():
                self._remove_at(selector)

    def delete(self, selector: Selector, *, prune: Sequence[Selector] = ()) -> None:
        if not selector:
            raise CodecError("cannot delete the root value")
        if self._remove_at(selector):
            self._prune(prune)

    def list_add(self, selector: Selector, item: JsonValue) -> tuple[Selector, ...]:
        node, used = _walk(self._root(), selector)
        if used != len(selector):
            created = self.set(selector, [item])
            return (*created, tuple(selector))
        if node.kind != "array":
            raise CodecError(f"{list(selector)} is not a list")
        wanted = canonical_json(item)
        if any(canonical_json(_python(e.value)) == wanted for e in node.elems):
            return ()
        source = self._source
        unit = _indent_unit(source)
        newline = _newline(source)

        def build(indent: str, compact: bool) -> str:
            return _render(item, indent=indent, unit=unit, newline=newline, compact=compact)

        self._apply(_insert(source, node, build, unit))
        return ()

    def list_remove(self, selector: Selector, item: JsonValue, *, prune: Sequence[Selector] = ()) -> None:
        node, used = _walk(self._root(), selector)
        if used != len(selector):
            return
        if node.kind != "array":
            raise CodecError(f"{list(selector)} is not a list")
        wanted = canonical_json(item)
        for index, elem in enumerate(node.elems):
            if canonical_json(_python(elem.value)) == wanted:
                self._apply(_remove(self._source, node, index))
                self._prune(prune)
                return
