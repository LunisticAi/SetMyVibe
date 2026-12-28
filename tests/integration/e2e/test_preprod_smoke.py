"""The preprod script rewrites the real Claude Code state file: a failed write must not damage it."""

from __future__ import annotations

import importlib.util
import json
import os
import stat
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "preprod_smoke.py"
ORIGINAL = '{"keep": 1}\n'


def _box(tmp_path: Path) -> Any:
    spec = importlib.util.spec_from_file_location("preprod_smoke", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    box = module.RealHome(tmp_path / "root")
    assert box.claude_state.is_relative_to(tmp_path)
    box.claude_state.write_text(ORIGINAL, encoding="utf-8")
    return box


def test_a_failed_replace_leaves_the_state_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    box = _box(tmp_path)
    before = sorted(box.claude_state.parent.iterdir())

    def fail(source: str, target: str) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="disk full"):
        box.trust_project()
    assert box.claude_state.read_text(encoding="utf-8") == ORIGINAL
    assert sorted(box.claude_state.parent.iterdir()) == before


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes and links")
def test_a_rewrite_keeps_the_mode_and_the_link(tmp_path: Path) -> None:
    box = _box(tmp_path)
    real = tmp_path / "dotfiles.json"
    box.claude_state.rename(real)
    box.claude_state.symlink_to(real)
    real.chmod(0o640)
    box.trust_project()
    box.forget_project()
    assert box.claude_state.is_symlink()
    assert stat.S_IMODE(real.stat().st_mode) == 0o640
    assert json.loads(real.read_text(encoding="utf-8")) == {"keep": 1, "projects": {}}
