from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from setmyvibe.contracts import Env
from setmyvibe.domains.configuration.operations.oplog import OperationLog
from setmyvibe.domains.configuration.operations.state import StatePaths
from tests.fakes.services import real_services


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes")
def test_the_log_file_is_private(tmp_path: Path) -> None:
    env = Env(os="linux", home=tmp_path, vars={"SETMYVIBE_STATE_DIR": str(tmp_path / "s")}, cwd=tmp_path)
    log = OperationLog(StatePaths(env), "op", real_services())
    previous = os.umask(0o002)
    try:
        log.info("one")
        log.error("two")
    finally:
        os.umask(previous)
    assert log.path.stat().st_mode & 0o777 == 0o600
    assert [line.split(" ", 2)[1:] for line in log.path.read_text().splitlines()] == [["INFO", "one"], ["ERROR", "two"]]
