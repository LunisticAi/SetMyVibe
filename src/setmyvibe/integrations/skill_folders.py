"""The SkillFolders integration: observe, place, remove, and restore skill folders and their store entries."""

from __future__ import annotations

import contextlib
import os
import secrets
import shutil
from pathlib import Path

from setmyvibe.contracts import (
    ApplyError,
    FilesystemPort,
    InstallMode,
    JsonValue,
    Overrides,
    TreeSpec,
    TreeState,
    record_store,
)
from setmyvibe.shared.engine.hashing import content_hash


def _apply_overrides(folder: Path, overrides: Overrides) -> None:
    for rel, data in overrides:
        target = folder / rel
        if data is not None:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            continue
        target.unlink(missing_ok=True)
        parent = target.parent
        while parent != folder:
            with contextlib.suppress(OSError):
                parent.rmdir()
            parent = parent.parent


class SkillFolders:
    """Implements SkillFolderPort. A symlink skill links to its store entry, a private copy of the source."""

    def __init__(self, files: FilesystemPort) -> None:
        self._files = files

    def _link_hash(self, target: Path, store: Path | None) -> str:
        if store is not None and target == store:
            content = self._files.tree_hash(target, links=True) if target.is_dir() else "absent"
            return content_hash(f"link:{target.as_posix()}\0{content}")
        return content_hash("link:" + target.as_posix())

    def observe(self, dest: Path, store: Path | None = None) -> TreeState:
        if dest.is_symlink():
            target = self._files.link_target(dest)
            assert target is not None
            return TreeState("link", target, self._link_hash(target, store))
        if dest.is_dir():
            return TreeState("dir", None, self._files.tree_hash(dest, links=True))
        if dest.exists():
            return TreeState("other", None, None)
        return TreeState("absent", None, None)

    def _write_store(self, spec: TreeSpec, store: Path) -> None:
        store.parent.mkdir(parents=True, exist_ok=True)
        token = secrets.token_hex(4)
        tmp = store.parent / f".{store.name}.setmyvibe-{token}.tmp"
        old = store.parent / f".{store.name}.setmyvibe-{token}.old"
        try:
            self._files.copy_tree(spec.source, tmp)
            _apply_overrides(tmp, spec.overrides)
            if store.exists():
                os.replace(store, old)
            os.replace(tmp, store)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            if old.exists() and not store.exists():
                os.replace(old, store)
            raise
        shutil.rmtree(old, ignore_errors=True)

    def place(self, dest: Path, spec: TreeSpec) -> dict[str, JsonValue]:
        if dest.exists() or dest.is_symlink():
            raise ApplyError(f"{dest} already exists")
        source = spec.source.as_posix()
        self._files.tree_files(spec.source)  # refuses a source folder that holds a symbolic link
        if spec.mode is InstallMode.SYMLINK:
            assert spec.store is not None
            self._write_store(spec, spec.store)
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                os.symlink(spec.store, dest, target_is_directory=True)
            except BaseException:
                shutil.rmtree(spec.store, ignore_errors=True)
                raise
            store = spec.store.as_posix()
            return {"mode": "symlink", "target": store, "source": source, "store": store, "files": {}}
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.parent / f".{dest.name}.setmyvibe-{secrets.token_hex(4)}.tmp"
        try:
            self._files.copy_tree(spec.source, tmp)
            _apply_overrides(tmp, spec.overrides)
            os.replace(tmp, dest)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
        files: dict[str, JsonValue] = {rel: sha for rel, sha in self._files.tree_files(dest).items()}
        return {"mode": "copy", "target": source, "source": source, "store": "", "files": files}

    def remove_store(self, store: Path) -> None:
        """Delete a store entry and its empty owner and skill folders; a store entry is derived state."""
        shutil.rmtree(store, ignore_errors=True)
        for folder in (store.parent, store.parent.parent):
            with contextlib.suppress(OSError):
                folder.rmdir()

    def remove(self, dest: Path, hints: dict[str, JsonValue]) -> None:
        if not dest.exists() and not dest.is_symlink():
            return
        if dest.is_symlink():
            target = self._files.link_target(dest)
            if target != Path(str(hints.get("target"))):
                raise ApplyError(f"{dest} changed since SetMyVibe placed it")
            dest.unlink()
            store = record_store(hints)
            if store is not None and store == target:
                self.remove_store(store)
            return
        if dest.is_dir():
            if dict(self._files.tree_files(dest, links=True)) != hints.get("files"):
                raise ApplyError(f"{dest} changed since SetMyVibe placed it")
            shutil.rmtree(dest)
            return
        raise ApplyError(f"{dest} changed since SetMyVibe placed it")

    def restore(self, dest: Path, backup: Path | None, hints: dict[str, JsonValue]) -> None:
        if dest.is_symlink() or dest.exists():
            with contextlib.suppress(OSError):
                if dest.is_symlink():
                    dest.unlink()
                else:
                    shutil.rmtree(dest)
        if str(hints.get("mode")) == InstallMode.SYMLINK.value:
            store = record_store(hints)
            if store is not None and backup is not None:
                # The backup is authoritative: a failed place can have left new content at the store path.
                shutil.rmtree(store, ignore_errors=True)
                store.parent.mkdir(parents=True, exist_ok=True)
                self._files.copy_tree(backup, store)
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.symlink(Path(str(hints["target"])), dest, target_is_directory=True)
        elif backup is not None:
            self._files.copy_tree(backup, dest)
