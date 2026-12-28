"""A minimal MCP server over stdio for the end-to-end tests.

Each argument KEY=VALUE is an environment variable that must hold VALUE. The
server exits at once when one does not, so an agent that resolves an
environment reference wrongly reports a failed connection.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from tests.integration.e2e.mcp_protocol import answer  # noqa: E402


def main() -> int:
    for argument in sys.argv[1:]:
        key, sep, value = argument.partition("=")
        if sep and os.environ.get(key) != value:
            sys.stderr.write(f"smv-e2e: {key} does not hold the expected value\n")
            return 3
    for line in sys.stdin:
        if not line.strip():
            continue
        reply = answer(json.loads(line))
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
