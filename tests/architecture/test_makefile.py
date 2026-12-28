"""The preprod targets of the Makefile record which commit the machine-wide tool was installed from."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MAKE = shutil.which("make")
GIT = shutil.which("git")

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or MAKE is None or GIT is None, reason="the preprod targets need make, git, and bash"
)

# Stands in for uv: it answers the two folder queries and lists one installed tool.
FAKE_UV = """#!/bin/sh
case "$*" in
  "tool dir --bin") echo "$FAKE_ROOT/bin" ;;
  "tool dir") echo "$FAKE_ROOT/tools" ;;
  "run stackemic tool list") printf 'setmyvibe\\t0.0.0\\tcli:setmyvibe\\n' ;;
  *) echo "unexpected uv call: $*" >&2; exit 64 ;;
esac
"""


class Preprod:
    """A fake uv tool folder, and the real Makefile that runs against it."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.tool = root / "tools" / "setmyvibe"
        self.record = self.tool / "setmyvibe-commit.txt"
        self.receipt = self.tool / "uv-receipt.toml"
        self.tool.mkdir(parents=True)
        self.receipt.write_text("[tool]\n", encoding="utf-8")
        os.utime(self.receipt, (1_000, 1_000))
        (root / "bin").mkdir()
        self.uv = self._script(root / "uv", FAKE_UV)
        self._script(root / "bin" / "setmyvibe", "#!/bin/sh\nexit 0\n")

    @staticmethod
    def _script(path: Path, text: str) -> Path:
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)
        return path

    def make(self, *args: str) -> str:
        assert MAKE is not None and GIT is not None
        path = os.pathsep.join([str(Path(GIT).parent), "/usr/bin", "/bin"])
        done = subprocess.run(
            [MAKE, "--no-print-directory", *args, f"UV={self.uv}"],
            cwd=ROOT,
            env={"PATH": path, "HOME": str(self.root), "FAKE_ROOT": str(self.root)},
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 0, done.stdout + done.stderr
        return done.stdout


@pytest.fixture
def preprod(tmp_path: Path) -> Preprod:
    return Preprod(tmp_path / "preprod")


def _head() -> str:
    assert GIT is not None
    return subprocess.run(
        [GIT, "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()


def test_info_shows_the_recorded_commit(preprod: Preprod) -> None:
    preprod.make("preprod-record-commit")
    assert preprod.record.read_text(encoding="utf-8").strip() == _head()
    assert f"commit: {_head()}" in preprod.make("preprod-info").splitlines()


def test_info_without_a_record_shows_unknown(preprod: Preprod) -> None:
    assert "commit: unknown" in preprod.make("preprod-info").splitlines()


def test_info_ignores_the_record_of_an_earlier_install(preprod: Preprod) -> None:
    # An upgrade outside the Makefile keeps the tool folder and rewrites the uv receipt: the record is then out of date.
    preprod.make("preprod-record-commit")
    later = preprod.record.stat().st_mtime + 60
    os.utime(preprod.receipt, (later, later))
    assert "commit: unknown" in preprod.make("preprod-info").splitlines()


def test_install_records_the_commit_after_the_tool_is_installed(preprod: Preprod) -> None:
    lines = preprod.make("--dry-run", "preprod-install").splitlines()
    install = next(i for i, line in enumerate(lines) if "tool install ." in line)
    record = next(i for i, line in enumerate(lines) if "setmyvibe-commit.txt" in line and "rev-parse HEAD" in line)
    info = next(i for i, line in enumerate(lines) if "commit: " in line)
    assert install < record < info
