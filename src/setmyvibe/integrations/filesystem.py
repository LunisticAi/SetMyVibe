"""The Filesystem integration: atomic writes, modes, links, skill folder hashes, and file locks."""

from __future__ import annotations

import contextlib
import functools
import hashlib
import os
import secrets
import shutil
import stat
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from types import TracebackType

from setmyvibe.contracts import InvalidInputError, LockTimeoutError

IS_WINDOWS = sys.platform == "win32"

if sys.platform == "win32":
    import msvcrt

    def _lock(fd: int) -> None:
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)

    def _unlock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _lock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


def _existing_ancestor(folder: Path) -> Path:
    probe = folder
    while not probe.is_dir():
        if probe.parent == probe:
            return probe
        probe = probe.parent
    return probe


@functools.cache
def _can_symlink(folder: str) -> bool:
    base = Path(folder)
    link = base / f".setmyvibe-link-{secrets.token_hex(4)}"
    try:
        os.symlink(base, link, target_is_directory=True)
        link.unlink()
    except (OSError, NotImplementedError):
        return False
    return True


class FileLock:
    def __init__(self, path: Path, *, timeout: float) -> None:
        self._path = path
        self._timeout = timeout
        self._fd: int | None = None

    def _try_lock(self, fd: int) -> bool:
        try:
            _lock(fd)
        except OSError:
            return False
        return True

    def __enter__(self) -> FileLock:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self._path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            if os.fstat(fd).st_size == 0:
                os.write(fd, b"\0")
            os.lseek(fd, 0, os.SEEK_SET)
            deadline = time.monotonic() + self._timeout
            while not self._try_lock(fd):
                if time.monotonic() >= deadline:
                    raise LockTimeoutError(f"Another SetMyVibe process holds {self._path}")
                time.sleep(0.05)
        except BaseException:
            os.close(fd)
            raise
        self._fd = fd
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        fd, self._fd = self._fd, None
        if fd is None:
            return
        with contextlib.suppress(OSError):
            _unlock(fd)
        os.close(fd)


def _replace_with_retry(src: Path, dst: Path) -> None:
    if not IS_WINDOWS:
        os.replace(src, dst)
        return
    for attempt in range(10):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == 9:
                raise
            time.sleep(min(0.05 * 2**attempt, 1.0))


def _fsync_folder(folder: Path) -> None:
    if IS_WINDOWS:
        return
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


_EXTENDED = "\\\\?\\"
_EXTENDED_UNC = _EXTENDED + "UNC\\"


def plain_link_text(raw: str) -> str:
    """os.readlink on Windows can return an extended-length path; return the plain form that was linked."""
    if raw.startswith(_EXTENDED_UNC):
        return "\\\\" + raw[len(_EXTENDED_UNC) :]
    if raw.startswith(_EXTENDED):
        return raw[len(_EXTENDED) :]
    return raw


class Filesystem:
    """Implements FilesystemPort."""

    def read_bytes(self, path: Path) -> bytes | None:
        """The content of the file, or None when there is none. A path that cannot be read raises."""
        try:
            return path.read_bytes()
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise InvalidInputError(f"Cannot read {path}: {exc.strerror or exc}") from exc

    def file_mode(self, path: Path) -> int | None:
        try:
            return stat.S_IMODE(path.stat().st_mode)
        except FileNotFoundError:
            return None

    def make_private_dirs(self, folder: Path) -> None:
        if folder.exists():
            return
        self.make_private_dirs(folder.parent)
        folder.mkdir(mode=0o700, exist_ok=True)

    def make_private_file(self, path: Path) -> None:
        """Remove the group and other permissions of an existing file. Windows has no such modes."""
        mode = self.file_mode(path)
        if mode is not None and not IS_WINDOWS:
            os.chmod(path, mode & 0o700)

    def write_destination(self, path: Path) -> Path:
        """The file that a write to path changes: the file behind every symbolic link, or path itself.

        A link that does not resolve yet names the file to create. A loop or a link to a folder raises.
        """
        if not path.is_symlink():
            return path
        try:
            real = path.resolve(strict=False)
        except (OSError, RuntimeError):
            raise InvalidInputError(f"{path} is a symbolic link loop") from None
        if real.is_symlink():
            raise InvalidInputError(f"{path} is a symbolic link loop")
        if real.is_dir():
            raise InvalidInputError(f"{path} links to the folder {real}, not to a file")
        return real

    def atomic_write(self, path: Path, data: bytes, *, secret: bool) -> None:
        """Replace the file at path in one step. Through a symbolic link, the file behind it changes and the link stays."""
        path = self.write_destination(path)
        prior_mode = self.file_mode(path)
        if not path.parent.exists():
            if IS_WINDOWS:
                path.parent.mkdir(parents=True, exist_ok=True)
            else:
                self.make_private_dirs(path.parent)
        tmp = path.parent / f".{path.name}.setmyvibe-{secrets.token_hex(4)}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            if not IS_WINDOWS:
                if prior_mode is not None:
                    os.chmod(tmp, prior_mode)
                else:
                    os.chmod(tmp, 0o600 if secret else 0o644)
            _replace_with_retry(tmp, path)
            _fsync_folder(path.parent)
        except BaseException:
            with contextlib.suppress(OSError):
                tmp.unlink()
            raise

    def delete_file(self, path: Path) -> None:
        with contextlib.suppress(FileNotFoundError):
            path.unlink()

    def can_symlink(self, folder: Path) -> bool:
        return _can_symlink(str(_existing_ancestor(folder.resolve(strict=False))))

    def link_target(self, path: Path) -> Path | None:
        if not path.is_symlink():
            return None
        target = Path(plain_link_text(os.readlink(path)))
        return target if target.is_absolute() else (path.parent / target)

    def tree_files(
        self, folder: Path, overrides: Sequence[tuple[str, bytes | None]] = (), *, links: bool = False
    ) -> dict[str, str]:
        """Hash of each file of a skill folder, as it is after the overrides.

        A symbolic link raises, as a source folder must not hold one. With links, for an installed folder,
        its entry is the hash of the link text: the link is never followed.
        """
        result: dict[str, str] = {}
        for path in sorted(folder.rglob("*")):
            if path.is_symlink():
                if not links:
                    raise InvalidInputError(f"{path} is a symbolic link inside a skill folder")
                text = os.fsencode(plain_link_text(os.readlink(path)))
                result[path.relative_to(folder).as_posix()] = "link:" + hashlib.sha256(text).hexdigest()
            elif path.is_file():
                data = self.read_bytes(path)
                if data is not None:
                    result[path.relative_to(folder).as_posix()] = hashlib.sha256(data).hexdigest()
        for rel, data in overrides:
            if data is None:
                result.pop(rel, None)
            else:
                result[rel] = hashlib.sha256(data).hexdigest()
        return dict(sorted(result.items()))

    def tree_hash(
        self, folder: Path, overrides: Sequence[tuple[str, bytes | None]] = (), *, links: bool = False
    ) -> str:
        files = self.tree_files(folder, overrides, links=links)
        text = "".join(f"{rel}\0{sha}\n" for rel, sha in files.items())
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def copy_tree(self, src: Path, dst: Path) -> None:
        """Copy a folder. A symbolic link stays a link with the same text; its target is not read."""
        shutil.copytree(src, dst, symlinks=True)

    def lock(self, path: Path, *, timeout: float) -> FileLock:
        return FileLock(path, timeout=timeout)
