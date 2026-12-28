from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from setmyvibe.contracts import InvalidInputError, LockTimeoutError
from setmyvibe.integrations import filesystem as fs_module
from setmyvibe.integrations.filesystem import FileLock, Filesystem, plain_link_text

fs = Filesystem()
posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes")


def test_atomic_write_creates_file(tmp_path: Path) -> None:
    target = tmp_path / "a" / "b.txt"
    fs.atomic_write(target, b"hello", secret=False)
    assert target.read_bytes() == b"hello"


@posix_only
def test_atomic_write_keeps_mode(tmp_path: Path) -> None:
    target = tmp_path / "f"
    target.write_bytes(b"x")
    target.chmod(0o640)
    fs.atomic_write(target, b"y", secret=True)
    assert fs.file_mode(target) == 0o640


@posix_only
def test_new_secret_file_is_private(tmp_path: Path) -> None:
    target = tmp_path / "f"
    fs.atomic_write(target, b"y", secret=True)
    assert fs.file_mode(target) == 0o600


def test_writes_through_a_link_and_keeps_it(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.write_bytes(b"x")
    link = tmp_path / "link"
    try:
        os.symlink("real", link)
    except OSError:
        pytest.skip("symbolic links are not available")
    fs.atomic_write(link, b"y", secret=False)
    assert link.is_symlink() and real.read_bytes() == b"y"
    assert fs.write_destination(link) == real.resolve()
    assert fs.write_destination(real) == real


def test_write_destination_of_a_dangling_link_is_its_target(tmp_path: Path) -> None:
    link = tmp_path / "link"
    try:
        os.symlink(tmp_path / "new" / "file", link)
    except OSError:
        pytest.skip("symbolic links are not available")
    fs.atomic_write(link, b"z", secret=False)
    assert link.is_symlink() and (tmp_path / "new" / "file").read_bytes() == b"z"


def test_write_destination_refuses_a_loop_and_a_folder(tmp_path: Path) -> None:
    a, b, folder = tmp_path / "a", tmp_path / "b", tmp_path / "folder"
    folder.mkdir()
    try:
        os.symlink(b, a)
        os.symlink(a, b)
        os.symlink(folder, tmp_path / "f", target_is_directory=True)
    except OSError:
        pytest.skip("symbolic links are not available")
    with pytest.raises(InvalidInputError, match="symbolic link loop"):
        fs.atomic_write(a, b"y", secret=False)
    with pytest.raises(InvalidInputError, match="links to the folder"):
        fs.write_destination(tmp_path / "f")


def test_replace_failure_keeps_original(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "f"
    target.write_bytes(b"orig")

    def boom(src: object, dst: object) -> None:
        raise OSError("boom")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        fs.atomic_write(target, b"new", secret=False)
    assert target.read_bytes() == b"orig"
    assert [p.name for p in tmp_path.iterdir() if p.is_file()] == ["f"]


def test_replace_retries_on_windows_permission_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    real_replace = os.replace

    def flaky(src: str | Path, dst: str | Path) -> None:
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError("busy")
        real_replace(src, dst)

    monkeypatch.setattr(fs_module, "IS_WINDOWS", True)
    monkeypatch.setattr(os, "replace", flaky)
    monkeypatch.setattr(fs_module.time, "sleep", lambda _s: None)
    src = tmp_path / "s"
    src.write_bytes(b"1")
    fs_module._replace_with_retry(src, tmp_path / "d")
    assert len(calls) == 3
    assert (tmp_path / "d").read_bytes() == b"1"


def test_read_bytes_absent(tmp_path: Path) -> None:
    assert fs.read_bytes(tmp_path / "none") is None
    fs.delete_file(tmp_path / "none")


def _make(folder: Path, content: bytes = b"a") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_bytes(content)
    (folder / "sub").mkdir(exist_ok=True)
    (folder / "sub" / "x.txt").write_bytes(b"x")
    return folder


def test_tree_hash_is_stable(tmp_path: Path) -> None:
    assert fs.tree_hash(_make(tmp_path / "a")) == fs.tree_hash(_make(tmp_path / "b"))


def test_tree_hash_changes_with_content(tmp_path: Path) -> None:
    assert fs.tree_hash(_make(tmp_path / "a")) != fs.tree_hash(_make(tmp_path / "b", b"other"))


def test_tree_with_inner_link_is_refused(tmp_path: Path) -> None:
    folder = _make(tmp_path / "a")
    try:
        os.symlink(folder / "SKILL.md", folder / "link")
    except OSError:
        pytest.skip("symbolic links are not available")
    with pytest.raises(InvalidInputError):
        fs.tree_hash(folder)


def test_link_target_absolute(tmp_path: Path) -> None:
    target = _make(tmp_path / "t")
    link = tmp_path / "l"
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError:
        pytest.skip("symbolic links are not available")
    assert fs.link_target(link) == target
    assert fs.link_target(target) is None


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX")
def test_can_symlink_true_on_posix(tmp_path: Path) -> None:
    assert fs.can_symlink(tmp_path / "new")


def test_copy_tree(tmp_path: Path) -> None:
    src = _make(tmp_path / "s")
    fs.copy_tree(src, tmp_path / "d")
    assert fs.tree_hash(src) == fs.tree_hash(tmp_path / "d")


LOCK_CHILD = """
import sys, time
from pathlib import Path
from setmyvibe.integrations.filesystem import FileLock
with FileLock(Path(sys.argv[1]), timeout=5):
    Path(sys.argv[2]).write_text("locked")
    time.sleep(3)
"""


def test_lock_is_exclusive_across_processes(tmp_path: Path) -> None:
    lock = tmp_path / "x.lock"
    flag = tmp_path / "flag"
    child = subprocess.Popen([sys.executable, "-c", LOCK_CHILD, str(lock), str(flag)])
    try:
        deadline = time.monotonic() + 10
        while not flag.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert flag.exists()
        with pytest.raises(LockTimeoutError), FileLock(lock, timeout=0.3):
            pass
    finally:
        child.wait(timeout=10)


def test_lock_is_released(tmp_path: Path) -> None:
    lock = tmp_path / "x.lock"
    for _ in range(2):
        with FileLock(lock, timeout=0.5):
            pass


def _skill(folder: Path, content: bytes = b"a") -> Path:
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_bytes(content)
    return folder


def test_link_target_drops_the_windows_extended_prefix(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # On Windows, os.readlink can return the extended form \\?\C:\... of the linked folder.
    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "link"
    os.symlink(target, link, target_is_directory=True)
    monkeypatch.setattr(os, "readlink", lambda path: "\\\\?\\" + str(target))
    assert fs.link_target(link) == target


@pytest.mark.parametrize(
    ("raw", "plain"),
    [
        ("\\\\?\\C:\\skills\\sk", "C:\\skills\\sk"),
        ("\\\\?\\UNC\\server\\share\\sk", "\\\\server\\share\\sk"),
        ("/home/user/skills/sk", "/home/user/skills/sk"),
    ],
)
def test_plain_link_text(raw: str, plain: str) -> None:
    assert plain_link_text(raw) == plain


@pytest.mark.skipif(sys.platform == "win32", reason="symbolic links need privileges on Windows")
def test_can_symlink_creates_no_folder(tmp_path: Path) -> None:
    base = tmp_path / "base"
    base.mkdir()
    assert fs.can_symlink(base / "a" / "b")
    assert list(base.iterdir()) == []


def test_tree_files_apply_overrides(tmp_path: Path) -> None:
    source = _skill(tmp_path / "a")
    (source / "notes.md").write_bytes(b"n")
    overrides = (("SKILL.md", b"new"), ("agents/openai.yaml", b"y"), ("notes.md", None))
    expected = _skill(tmp_path / "b", b"new")
    (expected / "agents").mkdir()
    (expected / "agents" / "openai.yaml").write_bytes(b"y")
    assert fs.tree_files(source, overrides) == fs.tree_files(expected)
    assert fs.tree_hash(source, overrides) == fs.tree_hash(expected)


def test_tree_hash_without_overrides_is_unchanged(tmp_path: Path) -> None:
    source = _skill(tmp_path / "a")
    assert fs.tree_hash(source, ()) == fs.tree_hash(source)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes")
def test_make_private_file_removes_group_and_other_modes(tmp_path: Path) -> None:
    target = tmp_path / "f"
    target.write_bytes(b"x")
    target.chmod(0o644)
    fs.make_private_file(target)
    assert fs.file_mode(target) == 0o600
    fs.make_private_file(tmp_path / "missing")


def _linked_folder(tmp_path: Path) -> tuple[Path, Path]:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret").write_bytes(b"s")
    folder = _skill(tmp_path / "installed")
    os.symlink(outside, folder / "inner", target_is_directory=True)
    return folder, outside


@pytest.mark.skipif(sys.platform == "win32", reason="symbolic links need privileges on Windows")
def test_tree_files_refuse_a_link_by_default(tmp_path: Path) -> None:
    folder, _ = _linked_folder(tmp_path)
    with pytest.raises(InvalidInputError, match="symbolic link inside a skill folder"):
        fs.tree_files(folder)


@pytest.mark.skipif(sys.platform == "win32", reason="symbolic links need privileges on Windows")
def test_tree_files_hash_the_text_of_a_link_without_following_it(tmp_path: Path) -> None:
    folder, outside = _linked_folder(tmp_path)
    files = fs.tree_files(folder, links=True)
    assert sorted(files) == ["SKILL.md", "inner"]
    assert files["inner"].startswith("link:")
    before = fs.tree_hash(folder, links=True)
    (outside / "secret").write_bytes(b"changed")
    assert fs.tree_hash(folder, links=True) == before
    (folder / "inner").unlink()
    os.symlink(tmp_path, folder / "inner", target_is_directory=True)
    assert fs.tree_hash(folder, links=True) != before


@pytest.mark.skipif(sys.platform == "win32", reason="symbolic links need privileges on Windows")
def test_copy_tree_copies_a_link_as_a_link(tmp_path: Path) -> None:
    folder, outside = _linked_folder(tmp_path)
    fs.copy_tree(folder, tmp_path / "copy")
    assert os.readlink(tmp_path / "copy" / "inner") == str(outside)


def test_read_bytes_of_a_folder_is_an_input_error(tmp_path: Path) -> None:
    with pytest.raises(InvalidInputError, match=re.escape(str(tmp_path))):
        fs.read_bytes(tmp_path)
