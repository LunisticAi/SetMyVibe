from __future__ import annotations

import sys

from setmyvibe.contracts import BlockedError, McpServer, PlanStaleError, SetmyvibeError, Vibe
from tests.fakes import api
from tests.fakes.services import current_env


def main() -> int:
    try:
        return run(sys.argv[1])
    except SetmyvibeError as exc:
        sys.stderr.write(f"{type(exc).__name__}: {exc}\n")
        return 4 if isinstance(exc, BlockedError) else 1


def run(owner: str) -> int:
    env = current_env()
    vibe = Vibe(owner=owner, resources=(McpServer(name=owner, command="srv", hosts=("codex",)),))
    for _attempt in range(10):
        plan = api.plan(vibe, hosts=["codex"], env=env)
        try:
            api.apply(plan, env=env)
        except PlanStaleError:
            continue
        return 0
    return 5


if __name__ == "__main__":
    sys.exit(main())
