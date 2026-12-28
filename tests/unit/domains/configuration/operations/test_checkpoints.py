from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from setmyvibe.contracts import Env
from setmyvibe.domains.configuration.operations.checkpoints import checkpoint
from tests.fakes.home import SYSTEM_VARIABLES


def _env(tmp_path: Path, **variables: str) -> Env:
    return Env(os="linux", home=tmp_path, vars=variables, cwd=tmp_path)


def test_log_file_receives_names(tmp_path: Path) -> None:
    log = tmp_path / "cp.log"
    env = _env(tmp_path, SETMYVIBE_TEST_CHECKPOINT_LOG=str(log))
    checkpoint("one", env)
    checkpoint("two", env)
    assert log.read_text().splitlines() == ["one", "two"]


def test_noop_without_environment(tmp_path: Path) -> None:
    checkpoint("anything", _env(tmp_path))


def test_crash_exits_97(tmp_path: Path) -> None:
    code = (
        "import os, sys\n"
        "from pathlib import Path\n"
        "from setmyvibe.contracts import Env\n"
        "from setmyvibe.domains.configuration.operations.checkpoints import checkpoint\n"
        "env = Env.from_mapping(os.environ, platform=sys.platform, home=Path.home(), cwd=Path.cwd())\n"
        "checkpoint('a', env); checkpoint('b', env); print('after')\n"
    )
    system = {name: os.environ[name] for name in SYSTEM_VARIABLES if name in os.environ}
    home = {"HOME": str(tmp_path), "USERPROFILE": str(tmp_path)}
    env = {**system, **home, "SETMYVIBE_TEST_CRASH_AT": "b", "PATH": ""}
    done = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=False)
    assert done.returncode == 97
    assert "after" not in done.stdout


def test_sleep_hook(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    slept: list[float] = []
    env = _env(tmp_path, SETMYVIBE_TEST_SLEEP_AT="x", SETMYVIBE_TEST_SLEEP_SECONDS="1.5")
    monkeypatch.setattr("setmyvibe.domains.configuration.operations.checkpoints.time.sleep", slept.append)
    checkpoint("x", env)
    checkpoint("y", env)
    assert slept == [1.5]
