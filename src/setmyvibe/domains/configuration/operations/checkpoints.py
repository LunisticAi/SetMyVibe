from __future__ import annotations

import os
import time

from setmyvibe.contracts import Env


def checkpoint(name: str, env: Env) -> None:
    """Test hooks: log the checkpoint, sleep at it, or end the process at it. The variables are SETMYVIBE_TEST_*."""
    log = env.var("SETMYVIBE_TEST_CHECKPOINT_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as handle:
            handle.write(name + "\n")
    if env.var("SETMYVIBE_TEST_SLEEP_AT") == name:
        time.sleep(float(env.var("SETMYVIBE_TEST_SLEEP_SECONDS") or 0))
    if env.var("SETMYVIBE_TEST_CRASH_AT") == name:
        os._exit(97)
