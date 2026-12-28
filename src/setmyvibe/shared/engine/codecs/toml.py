from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any, cast

import tomlkit
from tomlkit.exceptions import TOMLKitError

from setmyvibe.contracts import CodecError, JsonValue, Selector
from setmyvibe.shared.engine.hashing import MISSING, Missing, canonical_json

_BOM = chr(0xFEFF)
_HEADER_RE = re.compile(r"^[ \t]*(\[\[?)(.*?)\]\]?[ \t]*(?:#.*)?$")


def _split_key(text: str) -> list[str]:
    parts: list[str] = []
    index = 0
    size = len(text)
    while index < size:
        while index < size and text[index] in " \t":
            index += 1
        if index >= size:
            break
        if text[index] in "\"'":
            quote = text[index]
            end = index + 1
            while end < size and text[end] != quote:
                end += 2 if (quote == '"' and text[end] == "\\") else 1
            parts.append(text[index + 1 : end].replace('\\"', '"') if quote == '"' else text[index + 1 : end])
            index = end + 1
        else:
            end = index
            while end < size and text[end] not in ". \t":
                end += 1
            parts.append(text[index:end])
            index = end
        while index < size and text[index] in " \t":
            index += 1
        if index < size and text[index] == ".":
            index += 1
    return parts


def _headers(lines: list[str]) -> list[tuple[int, list[str]]]:
    found: list[tuple[int, list[str]]] = []
    for number, line in enumerate(lines):
        match = _HEADER_RE.match(line.rstrip("\r\n"))
        if match:
            found.append((number, _split_key(match.group(2))))
    return found


def _plain(value: Any) -> JsonValue:
    return cast(JsonValue, value)


def _unwrap(doc: Any) -> dict[str, Any]:
    return cast(dict[str, Any], doc.unwrap())


class TomlDocument:
    def __init__(self, source: str, *, bom: bool) -> None:
        self._source = source
        self._bom = bom

    @classmethod
    def parse(cls, data: bytes) -> TomlDocument:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise CodecError(f"not valid UTF-8: {exc}") from exc
        bom = text.startswith(_BOM)
        if bom:
            text = text[1:]
        document = cls(text, bom=bom)
        document._doc()
        return document

    def _doc(self) -> Any:
        try:
            return tomlkit.parse(self._source)
        except TOMLKitError as exc:
            raise CodecError(str(exc)) from exc

    def render(self) -> bytes:
        return ((_BOM if self._bom else "") + self._source).encode("utf-8")

    @property
    def _nl(self) -> str:
        return "\r\n" if "\r\n" in self._source else "\n"

    def _commit(self, doc: Any) -> None:
        text = tomlkit.dumps(doc)
        self._source = text

    def is_empty(self) -> bool:
        return not _unwrap(self._doc())

    def get(self, selector: Selector) -> JsonValue | Missing:
        node: Any = _unwrap(self._doc())
        for key in selector:
            if isinstance(node, dict) and isinstance(key, str) and key in node:
                node = cast(dict[str, Any], node)[key]
            elif isinstance(node, list) and isinstance(key, int) and 0 <= key < len(cast(list[Any], node)):
                node = cast(list[Any], node)[key]
            else:
                return MISSING
        return _plain(node)

    def _existing_depth(self, selector: Selector) -> int:
        node: Any = _unwrap(self._doc())
        for depth, key in enumerate(selector):
            if isinstance(node, dict) and isinstance(key, str) and key in node:
                node = cast(dict[str, Any], node)[key]
            elif isinstance(node, list) and isinstance(key, int) and 0 <= key < len(cast(list[Any], node)):
                node = cast(list[Any], node)[key]
            else:
                return depth
            if depth < len(selector) - 1 and not isinstance(node, (dict, list)):
                raise CodecError(
                    f"cannot select {selector[depth + 1]!r} through a scalar at {list(selector[: depth + 1])}"
                )
        return len(selector)

    def _lines(self) -> list[str]:
        return self._source.splitlines(keepends=True)

    def _region(self, path: Sequence[str | int]) -> tuple[int, int] | None:
        lines = self._lines()
        headers = _headers(lines)
        if not path:
            return 0, (headers[0][0] if headers else len(lines))
        want = [str(p) for p in path]
        for i, (number, parts) in enumerate(headers):
            if parts == want:
                return number + 1, (headers[i + 1][0] if i + 1 < len(headers) else len(lines))
        return None

    def _append_block(self, selector: Selector, value: JsonValue) -> None:
        nested: JsonValue = value
        for part in reversed(selector):
            if not isinstance(part, str):
                raise CodecError("cannot create a list index")
            nested = {part: nested}
        text = tomlkit.dumps(cast(Any, nested))
        nl = self._nl
        if nl == "\r\n":
            text = text.replace("\r\n", "\n").replace("\n", "\r\n")
        source = self._source
        if not source:
            self._source = text
        else:
            lead = "" if source.endswith(("\n", "\r")) else nl
            self._source = source + lead + nl + text
        self._doc()

    def _insert_key_line(self, path: Sequence[str | int], key: str, value: JsonValue) -> bool:
        region = self._region(path)
        if region is None:
            return False
        start, end = region
        lines = self._lines()
        at = start
        for index in range(end - 1, start - 1, -1):
            if lines[index].strip():
                at = index + 1
                break
        text = tomlkit.dumps(cast(Any, {key: value}))
        nl = self._nl
        if nl == "\r\n":
            text = text.replace("\r\n", "\n").replace("\n", "\r\n")
        if at > 0 and not lines[at - 1].endswith(("\n", "\r")):
            lines[at - 1] += nl
        lines.insert(at, text)
        self._source = "".join(lines)
        self._doc()
        return True

    def _remove_key_line(self, path: Sequence[str | int], key: str) -> bool:
        region = self._region(path)
        if region is None:
            return False
        start, end = region
        lines = self._lines()
        pattern = re.compile(
            r"^[ \t]*(?:" + re.escape(key) + r"|\"" + re.escape(key) + r"\"|'" + re.escape(key) + r"')[ \t]*="
        )
        for index in range(start, end):
            if pattern.match(lines[index]):
                line = lines[index]
                if (
                    line.count("[") != line.count("]")
                    or line.count("{") != line.count("}")
                    or '"""' in line
                    or "'''" in line
                ):
                    return False
                del lines[index]
                self._source = "".join(lines)
                self._doc()
                return True
        return False

    def set(self, selector: Selector, value: JsonValue) -> tuple[Selector, ...]:
        if not selector:
            raise CodecError("cannot replace the root value")
        depth = self._existing_depth(selector)
        if depth == len(selector):
            current = self.get(selector)
            if not isinstance(current, Missing) and canonical_json(current) == canonical_json(value):
                return ()
            doc = self._doc()
            parent: Any = doc
            for key in selector[:-1]:
                parent = parent[key]
            parent[selector[-1]] = value
            self._commit(doc)
            self._doc()
            return ()
        leaf = selector[-1]
        if not isinstance(selector[depth], str) or not isinstance(leaf, str):
            raise CodecError("cannot create a list index")
        if (
            depth == len(selector) - 1
            and not isinstance(value, dict)
            and self._insert_key_line(selector[:-1], leaf, value)
        ):
            return ()
        if isinstance(value, dict):
            self._append_block(selector, value)
        else:
            self._append_block(selector[:-1], {leaf: value})
        return tuple(tuple(selector[:j]) for j in range(depth + 1, len(selector)))

    def set_default(self, selector: Selector, value: JsonValue) -> tuple[Selector, ...]:
        if not isinstance(self.get(selector), Missing):
            return ()
        return self.set(selector, value)

    def _remove_block(self, path: Sequence[str | int]) -> bool:
        lines = self._lines()
        headers = _headers(lines)
        want = [str(p) for p in path]
        start: int | None = None
        end = len(lines)
        for number, parts in headers:
            if start is None:
                if parts == want:
                    start = number
            elif parts[: len(want)] != want:
                end = number
                break
        if start is None:
            return False
        first = start
        if first > 0 and not lines[first - 1].strip():
            first -= 1
        self._source = "".join(lines[:first] + lines[end:])
        self._doc()
        return True

    def _delete_key(self, path: Sequence[str | int]) -> None:
        key = path[-1]
        if isinstance(key, str) and self._remove_key_line(path[:-1], key):
            return
        doc = self._doc()
        parent: Any = doc
        for part in path[:-1]:
            parent = parent[part]
        del parent[key]
        self._commit(doc)
        self._doc()

    def _prune(self, prune: Sequence[Selector]) -> None:
        for container in reversed(prune):
            value = self.get(container)
            if isinstance(value, (dict, list)) and not value:
                if isinstance(value, dict) and self._remove_block(container):
                    continue
                if isinstance(value, list):
                    self._delete_key(container)

    def delete(self, selector: Selector, *, prune: Sequence[Selector] = ()) -> None:
        if not selector:
            raise CodecError("cannot delete the root value")
        current = self.get(selector)
        if isinstance(current, Missing):
            return
        if not (isinstance(current, dict) and self._remove_block(selector)):
            self._delete_key(selector)
        self._prune(prune)

    def list_add(self, selector: Selector, item: JsonValue) -> tuple[Selector, ...]:
        current = self.get(selector)
        if isinstance(current, Missing):
            created = self.set(selector, [item])
            return (*created, tuple(selector))
        if not isinstance(current, list):
            raise CodecError(f"{list(selector)} is not a list")
        wanted = canonical_json(item)
        if any(canonical_json(x) == wanted for x in current):
            return ()
        doc = self._doc()
        node: Any = doc
        for key in selector:
            node = node[key]
        node.append(item)
        self._commit(doc)
        self._doc()
        return ()

    def list_remove(self, selector: Selector, item: JsonValue, *, prune: Sequence[Selector] = ()) -> None:
        current = self.get(selector)
        if isinstance(current, Missing):
            return
        if not isinstance(current, list):
            raise CodecError(f"{list(selector)} is not a list")
        wanted = canonical_json(item)
        for index, existing in enumerate(current):
            if canonical_json(existing) == wanted:
                doc = self._doc()
                node: Any = doc
                for key in selector:
                    node = node[key]
                del node[index]
                self._commit(doc)
                self._doc()
                self._prune(prune)
                return
