from __future__ import annotations

from pathlib import Path

from setmyvibe.contracts import Env
from setmyvibe.domains.configuration.operations.backups import prune_backups, store_backup, store_tree_backup
from setmyvibe.domains.configuration.operations.state import StatePaths
from tests.fakes.services import real_services


def test_store_and_prune_keeps_newest_ten(tmp_path: Path) -> None:
    paths = StatePaths(Env(os="linux", home=tmp_path, vars={"SETMYVIBE_STATE_DIR": str(tmp_path / "s")}, cwd=tmp_path))
    for i in range(13):
        store_backup(paths, f"op{i:02d}", 0, b"x", real_services())
    prune_backups(paths, keep=10)
    names = sorted(p.name for p in paths.backups.iterdir())
    assert names == [f"op{i:02d}" for i in range(3, 13)]


def test_store_tree_backup(tmp_path: Path) -> None:
    paths = StatePaths(Env(os="linux", home=tmp_path, vars={"SETMYVIBE_STATE_DIR": str(tmp_path / "s")}, cwd=tmp_path))
    src = tmp_path / "skill"
    src.mkdir()
    (src / "SKILL.md").write_text("x")
    target = store_tree_backup(paths, "op", 1, src, real_services())
    assert (target / "SKILL.md").read_text() == "x"
