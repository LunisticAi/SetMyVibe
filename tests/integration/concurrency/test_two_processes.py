from __future__ import annotations

import json
import subprocess
import sys
import time
import tomllib
from pathlib import Path

from tests.integration.fault import support

DRIVER = Path(__file__).with_name("driver.py")


def _start(work: Path, owner: str, extra: dict[str, str] | None = None) -> subprocess.Popen[str]:
    env = {**support.env_vars(work), **(extra or {})}
    return subprocess.Popen(
        [sys.executable, str(DRIVER), owner],
        env=env,
        cwd=support.ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def _work() -> Path:
    work = support.make_work()
    (work / "home" / ".codex").mkdir(parents=True)
    return work


def test_second_process_times_out() -> None:
    work = _work()
    log = work / "checkpoints.log"
    first = _start(
        work,
        "alpha",
        {
            "SETMYVIBE_TEST_SLEEP_AT": "staged",
            "SETMYVIBE_TEST_SLEEP_SECONDS": "3",
            "SETMYVIBE_TEST_CHECKPOINT_LOG": str(log),
        },
    )
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline and not (log.exists() and "staged" in log.read_text()):
        time.sleep(0.05)
    second = _start(work, "beta", {"SETMYVIBE_LOCK_TIMEOUT": "0.3"})
    second_out, second_err = second.communicate(timeout=30)
    first_out, first_err = first.communicate(timeout=30)
    assert second.returncode == 4, second_err
    assert first.returncode == 0, first_err
    config = tomllib.loads((work / "home" / ".codex" / "config.toml").read_text())
    assert list(config["mcp_servers"]) == ["alpha"]
    assert (first_out, second_out) == ("", "")


def test_both_succeed_without_lost_update() -> None:
    work = _work()
    env = {"SETMYVIBE_LOCK_TIMEOUT": "20"}
    first = _start(work, "alpha", env)
    second = _start(work, "beta", env)
    first.communicate(timeout=60)
    second.communicate(timeout=60)
    assert first.returncode == 0 and second.returncode == 0
    config = tomllib.loads((work / "home" / ".codex" / "config.toml").read_text())
    assert sorted(config["mcp_servers"]) == ["alpha", "beta"]
    ledger = json.loads((work / "state" / "ledger.json").read_text())
    assert sorted(r["owner"] for r in ledger["records"]) == ["alpha", "beta"]
    assert sorted(ledger["vibes"]) == ["alpha", "beta"]
