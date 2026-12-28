from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.integration.fault import support


def test_the_work_folder_is_removed_when_the_process_ends(tmp_path: Path) -> None:
    code = "from tests.integration.fault import support; w = support.make_work(); assert w == support.make_work()"
    env = {**os.environ, "TMPDIR": str(tmp_path), "TEMP": str(tmp_path), "TMP": str(tmp_path)}
    done = subprocess.run([sys.executable, "-c", code], env=env, cwd=support.ROOT, capture_output=True, check=False)
    assert done.returncode == 0, done.stderr
    assert list(tmp_path.glob("smv-fault*")) == []


def test_env_vars_keep_the_windows_system_variables(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Windows starts a .cmd fake CLI through cmd.exe, which needs these variables in the child environment.
    values = {"SYSTEMROOT": "C:\\Windows", "COMSPEC": "C:\\Windows\\system32\\cmd.exe", "PATHEXT": ".COM;.EXE;.CMD"}
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    env = support.env_vars(tmp_path)
    for name, value in values.items():
        assert env[name] == value


def test_env_vars_leave_out_absent_system_variables(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("COMSPEC", raising=False)
    assert "COMSPEC" not in support.env_vars(tmp_path)
