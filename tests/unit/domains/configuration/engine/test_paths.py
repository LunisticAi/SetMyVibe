from __future__ import annotations

import os
from pathlib import Path

import pytest

from setmyvibe.contracts import PathEscapeError
from setmyvibe.domains.configuration.engine.paths import ensure_inside


def test_inside_passes(tmp_path: Path) -> None:
    assert ensure_inside(tmp_path, tmp_path / "a" / "b") == tmp_path / "a" / "b"


def test_escape_raises(tmp_path: Path) -> None:
    with pytest.raises(PathEscapeError):
        ensure_inside(tmp_path / "root", tmp_path / "root" / ".." / "other")


def test_linked_folder_inside_root_passes(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        os.symlink(outside, root / "link", target_is_directory=True)
    except OSError:
        pytest.skip("symbolic links are not available")
    assert ensure_inside(root, root / "link" / "x") == root / "link" / "x"
    with pytest.raises(PathEscapeError):
        ensure_inside(root, root / "link" / ".." / ".." / "outside" / "x")
