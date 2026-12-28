from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import jsonschema

from setmyvibe import application
from setmyvibe.shared.engine.envelope import load_schema

api = application()
IN_PROCESS = "import sys; from setmyvibe import application; sys.exit(application().cli.main(sys.argv[1:]))"
CONSOLE_SCRIPT = shutil.which("setmyvibe", path=str(Path(sys.executable).parent))


def run(*args: str) -> tuple[int, str]:
    """Run the CLI in process; return the exit code and stdout."""
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = api.cli.main(list(args))  # pyright: ignore[reportAttributeAccessIssue]
    return code, buffer.getvalue()


def run_json(*args: str) -> dict[str, Any]:
    code, out = run(*args)
    assert code == 0, out
    payload: dict[str, Any] = json.loads(out)
    jsonschema.validate(payload, load_schema())
    return payload


INPUT_ERROR_STATUSES = frozenset({400, 422})


def run_error(*args: str) -> dict[str, Any]:
    """Run a command that fails; return its error detail: the code, the message, and what the JSON after them adds.

    A failure with status 400 or 422 (invalid input) exits with code 2, as a usage error does; other failures exit 1.
    """
    code, out = run(*args)
    match = re.match(r"Error \[(\w+), status (\d+)\]: ", out)
    assert match is not None, out
    assert code == (2 if int(match.group(2)) in INPUT_ERROR_STATUSES else 1), out
    message, _, details = out[match.end() :].strip().partition("\n{")
    # The JSON object follows only when it adds something.
    more: dict[str, Any] = json.loads("{" + details)["detail"] if details else {}
    detail = {"code": match.group(1), "message": message, **more}
    assert detail["code"] == match.group(1), out
    return detail


def write_plan(command: str, *args: str) -> dict[str, Any]:
    """Preview a mutating command, then run it with the digest of the preview."""
    digest = run_json(command, *args)["plan_digest"]
    return run_json(command, *args, "--expect", digest)


def run_subprocess(
    *args: str, env: dict[str, str] | None = None, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """Run the CLI application in a new Python process, without the Stackemic runtime (crash points need this)."""
    return subprocess.run(
        [sys.executable, "-c", IN_PROCESS, *args],
        env={**os.environ, **(env or {})},
        capture_output=True,
        text=True,
        check=False,
        cwd=cwd or os.environ["HOME"],
    )


def run_console_script(
    *args: str, runtime_root: Path, env: dict[str, str] | None = None, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """Run the installed setmyvibe console script: the Stackemic CLI launcher and its shared runtime."""
    assert CONSOLE_SCRIPT is not None, "the setmyvibe console script is not installed"
    return subprocess.run(
        [CONSOLE_SCRIPT, *args],
        env={**os.environ, "STACKEMIC_ISOLATED_RUNTIME_ROOT": str(runtime_root), **(env or {})},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        cwd=cwd or os.environ["HOME"],
    )
