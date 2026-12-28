from __future__ import annotations

import hashlib

from setmyvibe.shared.engine.hashing import MISSING, canonical_json, content_hash


def test_canonical_json() -> None:
    assert canonical_json({"b": 1, "a": [1, "é"]}) == '{"a":[1,"é"],"b":1}'


def test_hash_ignores_key_order() -> None:
    assert content_hash({"a": 1, "b": 2}) == content_hash({"b": 2, "a": 1})


def test_hash_of_bytes() -> None:
    assert content_hash(b"x") == hashlib.sha256(b"x").hexdigest()


def test_missing_is_falsy() -> None:
    assert not MISSING
    assert repr(MISSING) == "MISSING"
