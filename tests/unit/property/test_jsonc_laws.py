from __future__ import annotations

import json
import string
from typing import cast

from hypothesis import given, settings
from hypothesis import strategies as st

from setmyvibe.contracts import JsonValue
from setmyvibe.shared.engine.codecs.jsonc import JsonDocument

KEYS = st.text(alphabet=string.ascii_letters, min_size=1, max_size=8)
SCALARS = st.one_of(
    st.none(), st.booleans(), st.integers(-1000, 1000), st.text(alphabet=string.printable.strip() + "é", max_size=10)
)
VALUES = st.recursive(
    SCALARS,
    lambda inner: st.one_of(st.lists(inner, max_size=3), st.dictionaries(KEYS, inner, max_size=3)),
    max_leaves=6,
)
OBJECTS = st.dictionaries(KEYS, VALUES, max_size=4)


@st.composite
def documents(draw: st.DrawFn) -> tuple[bytes, dict[str, JsonValue]]:
    data = cast(dict[str, JsonValue], draw(OBJECTS))
    indent = draw(st.sampled_from([2, 4, "\t"]))
    newline = draw(st.sampled_from(["\n", "\r\n"]))
    bom = draw(st.booleans())
    trailing = draw(st.booleans())
    comment = draw(st.booleans())
    text = json.dumps(data, indent=indent, ensure_ascii=False)
    lines = text.split("\n")
    out: list[str] = []
    for i, line in enumerate(lines):
        stripped = line.rstrip()
        nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
        if trailing and nxt in ("}", "]") and not stripped.endswith(("{", "[", ",")):
            stripped += ","
        out.append(stripped)
        if comment and stripped.endswith(","):
            out.append(line[: len(line) - len(line.lstrip())] + "// c")
    body = newline.join(out) + draw(st.sampled_from(["", newline]))
    return ((chr(0xFEFF) if bom else "") + body).encode("utf-8"), data


@settings(max_examples=200, deadline=None)
@given(documents())
def test_round_trip(doc: tuple[bytes, dict[str, JsonValue]]) -> None:
    data, expected = doc
    parsed = JsonDocument.parse(data)
    assert parsed.render() == data
    assert parsed.get(()) == expected


@settings(max_examples=200, deadline=None)
@given(documents(), KEYS, VALUES)
def test_set_delete_inverse(doc: tuple[bytes, dict[str, JsonValue]], key: str, value: JsonValue) -> None:
    data, expected = doc
    if key in expected:
        key = key + "_new"
    parsed = JsonDocument.parse(data)
    created = parsed.set(("smv", key), value)
    after = JsonDocument.parse(parsed.render())
    assert after.get(("smv", key)) == value
    for k, v in expected.items():
        if k != "smv":
            assert after.get((k,)) == v
    parsed.delete(("smv", key), prune=created)
    assert parsed.render() == data


@settings(max_examples=200, deadline=None)
@given(documents(), KEYS, VALUES)
def test_list_add_remove_inverse(doc: tuple[bytes, dict[str, JsonValue]], key: str, item: JsonValue) -> None:
    data, expected = doc
    if key in expected:
        key = key + "_new"
    parsed = JsonDocument.parse(data)
    created = parsed.list_add(("smv", key), item)
    assert JsonDocument.parse(parsed.render()).get(("smv", key)) == [item]
    parsed.list_remove(("smv", key), item, prune=created)
    assert parsed.render() == data


@settings(max_examples=200, deadline=None)
@given(documents(), VALUES)
def test_render_is_valid_after_top_level_set(doc: tuple[bytes, dict[str, JsonValue]], value: JsonValue) -> None:
    data, expected = doc
    parsed = JsonDocument.parse(data)
    parsed.set(("zzz_key",), value)
    again = JsonDocument.parse(parsed.render())
    assert again.get(()) == {**expected, "zzz_key": value}
