"""The identity of a skill folder that setmyvibe places."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

from setmyvibe.contracts import InstallMode, TreeSpec
from setmyvibe.shared.engine.hashing import content_hash

TreeHash = Callable[[Path, Sequence[tuple[str, bytes | None]]], str]


def desired_state_hash(spec: TreeSpec, tree_hash: TreeHash) -> str:
    if spec.mode is InstallMode.SYMLINK:
        assert spec.store is not None
        return content_hash(f"link:{spec.store.as_posix()}\0{tree_hash(spec.source, spec.overrides)}")
    return tree_hash(spec.source, spec.overrides)
