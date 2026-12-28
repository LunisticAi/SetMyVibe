from __future__ import annotations

import shutil
from pathlib import Path

from setmyvibe.contracts import Services
from setmyvibe.domains.configuration.operations.state import StatePaths


def store_backup(paths: StatePaths, operation_id: str, index: int, data: bytes, services: Services) -> Path:
    target = paths.backups / operation_id / str(index)
    services.files.atomic_write(target, data, secret=True)
    return target


def store_tree_backup(paths: StatePaths, operation_id: str, index: int, folder: Path, services: Services) -> Path:
    target = paths.backups / operation_id / str(index)
    target.parent.mkdir(parents=True, exist_ok=True)
    services.files.copy_tree(folder, target)
    return target


def prune_backups(paths: StatePaths, keep: int = 10) -> None:
    if not paths.backups.exists():
        return
    folders = sorted(p for p in paths.backups.iterdir() if p.is_dir())
    for old in folders[: max(0, len(folders) - keep)]:
        shutil.rmtree(old, ignore_errors=True)
