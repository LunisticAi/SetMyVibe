from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from setmyvibe.contracts import CodecError, JsonValue, Location, Operation, Services, Strategy, TreeSpec
from setmyvibe.domains.configuration.engine.skill_tree import desired_state_hash
from setmyvibe.shared.engine.codecs import codec_for
from setmyvibe.shared.engine.codecs.markdown import MarkdownDocument
from setmyvibe.shared.engine.hashing import Missing, canonical_json, content_hash


@dataclass(frozen=True, slots=True)
class Observed:
    present: bool
    value: JsonValue | bytes | None
    hash: str | None
    file_hash: str | None
    error: str | None = None


def normalize_block(text: str) -> str:
    return text.replace("\r\n", "\n").rstrip("\n")


def desired_hash_of(operation: Operation, value: JsonValue | bytes | TreeSpec, services: Services) -> str:
    if isinstance(value, TreeSpec):
        return desired_state_hash(value, services.files.tree_hash)
    if operation is Operation.BLOCK_SET:
        return content_hash(normalize_block(str(value)))
    if isinstance(value, bytes):
        return content_hash(value)
    return content_hash(value)


def _absent(file_hash: str | None = None, error: str | None = None) -> Observed:
    return Observed(present=False, value=None, hash=None, file_hash=file_hash, error=error)


def observe_location(
    location: Location,
    operation: Operation,
    desired: JsonValue | bytes | TreeSpec = None,
    *,
    services: Services,
    store: Path | None = None,
) -> Observed:
    if location.strategy is Strategy.TREE:
        if store is None and isinstance(desired, TreeSpec):
            store = desired.store
        state = services.skills.observe(location.path, store)
        if state.kind == "absent":
            return _absent()
        value: JsonValue
        if state.kind == "link":
            value = {"link": state.target.as_posix() if state.target else None}
        elif state.kind == "dir":
            value = {"dir": state.hash}
        else:
            value = {"other": True}
        return Observed(True, value, state.hash or content_hash("other"), None)
    if location.strategy is Strategy.CLI:
        return _observe_document(location.path, location.selector, operation, desired, services, file_hash=False)
    return _observe_file(location, operation, desired, services)


def _observe_file(
    location: Location, operation: Operation, desired: JsonValue | bytes | TreeSpec, services: Services
) -> Observed:
    data = services.files.read_bytes(location.path)
    file_hash = content_hash(data) if data is not None else None
    if operation in (Operation.WRITE_FILE, Operation.DELETE_FILE):
        if data is None:
            return _absent()
        return Observed(True, data, content_hash(data), file_hash)
    if data is None:
        return _absent()
    return _observe_document(location.path, location.selector, operation, desired, services, file_hash=True, data=data)


def _observe_document(
    path: Path,
    selector: tuple[str | int, ...],
    operation: Operation,
    desired: JsonValue | bytes | TreeSpec,
    services: Services,
    *,
    file_hash: bool,
    data: bytes | None = None,
) -> Observed:
    raw = data if data is not None else services.files.read_bytes(path)
    if raw is None:
        return _absent()
    fhash = content_hash(raw) if file_hash else None
    try:
        if operation in (Operation.BLOCK_SET, Operation.BLOCK_DELETE):
            markdown = codec_for(path)(raw)
            if not isinstance(markdown, MarkdownDocument):
                raise CodecError(f"{path.name} is not a Markdown file")
            text = markdown.get_block(str(selector[1]) if len(selector) == 2 else "")
            if isinstance(text, Missing):
                return _absent(fhash)
            norm = normalize_block(text)
            return Observed(True, norm, content_hash(norm), fhash)
        document = codec_for(path)(raw)
        if isinstance(document, MarkdownDocument):
            raise CodecError(f"{path.name} is a Markdown file")
        if operation in (Operation.LIST_ADD, Operation.LIST_REMOVE):
            current = document.get(selector)
            if isinstance(current, Missing) or not isinstance(current, list):
                return _absent(fhash)
            wanted = canonical_json(desired) if not isinstance(desired, (bytes, TreeSpec)) else ""
            for item in current:
                if canonical_json(item) == wanted:
                    return Observed(True, item, content_hash(item), fhash)
            return _absent(fhash)
        found = document.get(selector)
        if isinstance(found, Missing):
            return _absent(fhash)
        return Observed(True, found, content_hash(found), fhash)
    except CodecError as exc:
        return _absent(fhash, f"{path} does not parse: {exc}")
