from __future__ import annotations

import string
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from setmyvibe.shared.engine.codecs.toml import TomlDocument
from tests.unit.shared.engine.codecs.helpers import fixture_files

NAMES = st.text(alphabet=string.ascii_lowercase + "_", min_size=1, max_size=8)
SCALARS = st.one_of(st.booleans(), st.integers(-1000, 1000), st.text(alphabet=string.ascii_letters + " -", max_size=10))
FIXTURES = [p.read_bytes() for p in fixture_files("toml")]


@settings(max_examples=100, deadline=None)
@given(st.sampled_from(FIXTURES), NAMES, st.dictionaries(NAMES, SCALARS, min_size=1, max_size=3))
def test_set_table_delete_inverse(data: bytes, name: str, table: dict[str, object]) -> None:
    doc = TomlDocument.parse(data)
    if doc.get(("zz_servers", name)).__class__.__name__ != "Missing":
        return
    created = doc.set(("zz_servers", name), table)  # type: ignore[arg-type]
    assert TomlDocument.parse(doc.render()).get(("zz_servers", name)) == table
    doc.delete(("zz_servers", name), prune=created)
    assert doc.render() == data


@settings(max_examples=100, deadline=None)
@given(st.sampled_from(FIXTURES), NAMES, SCALARS)
def test_set_scalar_delete_inverse(data: bytes, name: str, value: object) -> None:
    doc = TomlDocument.parse(data)
    if doc.get((f"zz_{name}",)).__class__.__name__ != "Missing":
        return
    created = doc.set((f"zz_{name}",), value)  # type: ignore[arg-type]
    assert TomlDocument.parse(doc.render()).get((f"zz_{name}",)) == value
    doc.delete((f"zz_{name}",), prune=created)
    assert doc.render() == data


assert Path
