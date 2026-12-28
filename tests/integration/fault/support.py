from __future__ import annotations

import functools
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from setmyvibe.contracts import Env
from tests.fakes.home import install_fake_cli, system_variables

ROOT = Path(__file__).resolve().parents[3]
DRIVER = ROOT / "tests" / "integration" / "fault" / "driver.py"
TOOLS = ("claude", "codex", "opencode", "pi", "cursor-agent", "code")


@functools.cache
def _temp_root() -> tempfile.TemporaryDirectory[str]:
    """One folder for each process. It is removed when the process ends."""
    return tempfile.TemporaryDirectory(prefix="smv-fault-", ignore_cleanup_errors=True)


def make_work() -> Path:
    """Return a clean work folder. The path is stable inside one process so that hashes of paths compare equal."""
    work = Path(_temp_root().name) / "work"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir()
    (work / "home").mkdir()
    install_fake_cli(work / "bin", TOOLS, sys.executable)
    return work


def env_vars(work: Path) -> dict[str, str]:
    return {
        "HOME": str(work / "home"),
        "USERPROFILE": str(work / "home"),
        "SETMYVIBE_STATE_DIR": str(work / "state"),
        "SETMYVIBE_CONFIG_DIR": str(work / "config"),
        "SETMYVIBE_DATA_DIR": str(work / "data"),
        "SETMYVIBE_LOCK_TIMEOUT": "2",
        "PATH": str(work / "bin") + os.pathsep + str(Path(sys.executable).parent),
        "PYTHONPATH": str(ROOT),
        "SETMYVIBE_FAKE_CLI_LOG": str(work / "fakecli.log"),
        **system_variables(),
    }


def env_for(work: Path) -> Env:
    return Env(os="linux", home=work / "home", vars=env_vars(work), cwd=work)


def run_driver(work: Path, scenario: str, extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = {**env_vars(work), **(extra or {})}
    return subprocess.run(
        [sys.executable, str(DRIVER), scenario], env=env, capture_output=True, text=True, check=False, cwd=ROOT
    )


def host_state(work: Path) -> dict[str, object]:
    marker = work.as_posix()

    def clean_text(text: str) -> str:
        return text.replace(marker, "<WORK>")

    state: dict[str, object] = {}
    home = work / "home"
    for path in sorted(home.rglob("*")):
        relative = path.relative_to(home).as_posix()
        if "skills-src" in relative:
            continue
        if path.is_symlink():
            state[relative + "@link"] = clean_text(os.readlink(path))
        elif path.is_file():
            data = path.read_bytes().replace(marker.encode(), b"<WORK>")
            state[relative] = json.loads(data) if relative.endswith(".claude.json") else data
    data = work / "data"
    for path in sorted(data.rglob("*")):
        relative = "<data>/" + path.relative_to(data).as_posix()
        if path.is_symlink():
            state[relative + "@link"] = clean_text(os.readlink(path))
        elif path.is_file():
            state[relative] = path.read_bytes().replace(marker.encode(), b"<WORK>")
    ledger = work / "state" / "ledger.json"
    if ledger.exists():
        parsed = json.loads(clean_text(ledger.read_text(encoding="utf-8")))
        for record in parsed["records"]:
            record.pop("applied_at", None)
        for vibe in parsed["vibes"].values():
            vibe.pop("applied_at", None)
        state["<ledger>"] = parsed
    return state


def snapshot_dir(work: Path, target: Path) -> None:
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(work, target, symlinks=True)


def restore_dir(source: Path, work: Path) -> None:
    for child in work.iterdir():
        if child.name in ("bin",):
            continue
        if child.is_symlink() or child.is_file():
            child.unlink()
        else:
            shutil.rmtree(child)
    for child in source.iterdir():
        if child.name in ("bin",):
            continue
        destination = work / child.name
        if child.is_dir() and not child.is_symlink():
            shutil.copytree(child, destination, symlinks=True)
        else:
            shutil.copy2(child, destination, follow_symlinks=False)
