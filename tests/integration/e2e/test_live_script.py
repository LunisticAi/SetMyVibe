"""The live script gives the container the sources, but not the credentials that a checkout stores for Git."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent / "docker" / "live.sh"
pytestmark = pytest.mark.skipif(os.name == "nt", reason="live.sh is a POSIX script")


def _run(tmp_path: Path, *, git_config: bool) -> list[str]:
    """The arguments of the docker run call for a throwaway copy of the repository."""
    repository = tmp_path / "setmyvibe"
    script = repository / "tests" / "integration" / "e2e" / "docker" / "live.sh"
    script.parent.mkdir(parents=True)
    shutil.copy(SCRIPT, script)
    for folder in (repository, tmp_path / "Stackemic"):
        folder.mkdir(exist_ok=True)
        if git_config:
            (folder / ".git").mkdir()
            (folder / ".git" / "config").write_text("[core]\n", encoding="utf-8")
    bin_dir = tmp_path / "docker-bin"
    bin_dir.mkdir()
    log = tmp_path / "docker.log"
    docker = bin_dir / "docker"
    docker.write_text(f'#!/bin/sh\n[ "$1" != run ] || printf "%s\\n" "$@" > "{log}"\n', encoding="utf-8")
    docker.chmod(0o755)
    path = os.pathsep.join([str(bin_dir), "/usr/bin", "/bin"])
    subprocess.run(["sh", str(script), "-k", "x"], env={"PATH": path}, check=True, timeout=60)
    return log.read_text(encoding="utf-8").splitlines()


def test_git_configuration_is_hidden_from_the_container(tmp_path: Path) -> None:
    args = _run(tmp_path, git_config=True)
    for target in ("/src/.git/config", "/Stackemic/.git/config"):
        mount = args.index(f"/dev/null:{target}:ro")
        assert args[mount - 1] == "-v"
        assert mount < args.index("setmyvibe-agents")
    assert args[-2:] == ["-k", "x"]


def test_a_checkout_without_a_git_folder_adds_no_mount(tmp_path: Path) -> None:
    args = _run(tmp_path, git_config=False)
    assert not [a for a in args if a.startswith("/dev/null:")]
