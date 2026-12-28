"""The Processes integration: find tools, run them, and run host commands."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from setmyvibe.contracts import CliSpec, Completed, Env, HostCommandError


class Processes:
    """Implements ProcessPort for the environment of one request."""

    def __init__(self, env: Env) -> None:
        self._env = env

    def which(self, name: str) -> Path | None:
        """The absolute path of a tool from an absolute PATH entry; a name that is already absolute stands for itself.

        Each candidate carries its folder: for a bare name, Windows searches the current folder before PATH.
        """
        if os.path.isabs(name):
            candidates = [name]
        elif os.path.dirname(name):
            candidates = []
        else:
            entries = self._env.vars.get("PATH", "").split(os.pathsep)
            candidates = [os.path.join(entry, name) for entry in entries if os.path.isabs(entry)]
        for candidate in (named for path in candidates for named in self._with_endings(path)):
            found = shutil.which(candidate)
            if found:
                return Path(found)
        return None

    def _with_endings(self, path: str) -> list[str]:
        """The file names that Windows can start for a path; Python 3.11 adds no ending to a path with a folder."""
        if self._env.os != "windows" and sys.platform != "win32":
            return [path]
        endings = [e for e in self._env.vars.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";") if e]
        if path.lower().endswith(tuple(e.lower() for e in endings)):
            return [path]
        return [path + ending for ending in endings]

    def running(self, name: str) -> bool:
        try:
            if sys.platform == "win32":
                done = subprocess.run(
                    ["tasklist", "/FI", f"IMAGENAME eq {name}.exe", "/NH"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                return done.returncode != 0 or f"{name}.exe".lower() in done.stdout.lower()
            done = subprocess.run(["pgrep", "-x", name], capture_output=True, timeout=10, check=False)
            return done.returncode == 0 or done.returncode > 1
        except (OSError, subprocess.TimeoutExpired):
            return True

    def exists(self, path: Path) -> bool:
        return path.exists()

    def run(self, argv: Sequence[str], *, timeout: float = 30, cwd: Path | None = None) -> Completed:
        exe = self.which(argv[0])
        if exe is None:
            raise HostCommandError(f"{argv[0]} not found")
        try:
            done = subprocess.run(
                [str(exe), *argv[1:]],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                cwd=cwd,
                env=dict(self._env.vars),
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise HostCommandError(f"{argv[0]} timed out after {timeout} s") from exc
        return Completed(done.returncode, done.stdout, done.stderr)

    def version(self, executable: Path, args: tuple[str, ...]) -> str | None:
        done = self.run([str(executable), *args], timeout=5)
        lines = (done.stdout or done.stderr).strip().splitlines()
        return lines[0].strip() if done.returncode == 0 and lines else None

    def run_cli(self, spec: CliSpec, *, timeout: float = 30) -> None:
        done = self.run(spec.argv, timeout=timeout, cwd=spec.cwd)
        if done.returncode != 0:
            tail = " | ".join(line for line in done.stderr.strip().splitlines()[-5:])
            raise HostCommandError(f"{' '.join(spec.argv[:3])} failed with exit {done.returncode}: {tail}")
