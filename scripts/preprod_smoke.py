"""Try the installed SetMyVibe tool on this machine with a demo owner.

Without --apply, the script runs plan twice and checks that plan wrote no file.
With --apply, it also applies one demo MCP server to the detected agents, asks
each installed agent to load it, removes it, and checks that every touched file
holds its first content again. It always removes the demo owner at the end.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.integration.e2e.agents import AGENTS  # noqa: E402
from tests.integration.e2e.sandbox import STDIO_SERVER, Sandbox  # noqa: E402

OWNER = "setmyvibe-preprod"
SERVER = "setmyvibe-preprod"


def _write_state(state: Path, data: dict[str, Any]) -> None:
    """Replace the file in one step: it is the real state of Claude Code, and a partial write would lose it."""
    target = state.resolve()  # a linked file stays a link
    descriptor, name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.")
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(data, indent=2) + "\n")
        if target.exists():
            shutil.copymode(target, temporary)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


class RealHome(Sandbox):
    """The real home folder and environment. Only the project folder and the vibe file are temporary."""

    def __init__(self, root: Path) -> None:
        super().__init__(root, os.environ.get("PATH", ""))
        self.home = Path.home()

    def env(self, extra: Mapping[str, str] | None = None) -> dict[str, str]:
        env = dict(os.environ)
        env.update(extra or {})
        return env

    @property
    def claude_state(self) -> Path:
        return self.home / ".claude.json"

    def trust_project(self) -> None:
        """Claude Code checks no server in a folder whose trust dialog is not accepted: accept it for the project."""
        state = self.claude_state
        data = json.loads(state.read_text(encoding="utf-8")) if state.is_file() else {}
        data.setdefault("projects", {}).setdefault(str(self.project), {})["hasTrustDialogAccepted"] = True
        _write_state(state, data)

    def forget_project(self) -> None:
        """Remove the entry of the temporary project that trust_project and Claude Code added."""
        state = self.claude_state
        if not state.is_file():
            return
        data = json.loads(state.read_text(encoding="utf-8"))
        if str(self.project) in data.get("projects", {}):
            del data["projects"][str(self.project)]
            _write_state(state, data)


class Smoke:
    def __init__(self, box: RealHome, tool: Path) -> None:
        self.box = box
        self.tool = tool
        self.failures: list[str] = []

    def cli(self, *args: str) -> tuple[int, dict[str, Any]]:
        result = subprocess.run(
            [str(self.tool), *args],
            cwd=self.box.project,
            env=self.box.env(),
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        try:
            payload: dict[str, Any] = json.loads(result.stdout)
        except json.JSONDecodeError:
            payload = {"error": (result.stdout + result.stderr).strip()}
        return result.returncode, payload

    def write(self, *args: str) -> tuple[int, dict[str, Any]]:
        """Preview a mutating command, then run it with the plan digest of that preview."""
        code, preview = self.cli(*args)
        if code != 0 or "plan_digest" not in preview:
            return code, preview
        return self.cli(*args, "--expect", str(preview["plan_digest"]))

    def check(self, ok: bool, message: str) -> None:
        print(("  ok    " if ok else "  FAIL  ") + message)
        if not ok:
            self.failures.append(message)

    def run(self, apply: bool) -> int:
        vibe = str(self.box.vibe_path)
        code, plan = self.cli("plan", "--vibe-file", vibe)
        if code != 0:
            print(f"plan exited {code}: {plan.get('error') or plan}")
            return 1
        print(f"SetMyVibe {self.tool}")
        print(f"agents: {', '.join(plan['hosts']) or 'none detected'}")
        for change in plan["changes"]:
            hosts = ",".join(change["host_ids"])
            reason = f"  ({change['reason']})" if change["reason"] else ""
            print(f"  {change['status']:8} {hosts:16} {change['location']['path']}{reason}")
        writes = [c for c in plan["changes"] if c["status"] != "blocked"]
        if not writes:
            print("No detected agent can take the demo server.")
            return 1
        paths = {Path(c["location"]["path"]) for c in writes}
        before = self.box.snapshot(paths)
        self.cli("plan", "--vibe-file", vibe)
        self.check(self.box.snapshot(paths) == before, "plan writes no file")
        if not apply:
            return 1 if self.failures else 0
        hosts = sorted({h for c in writes for h in c["host_ids"]})
        if "claude" in hosts:
            self.box.trust_project()
        try:
            code, applied = self.write("apply", "--vibe-file", vibe)
            self.check(code == 0 and applied.get("applied") is True, f"apply exits 0 (exit {code})")
            code, status = self.cli("status", "--owner", OWNER)
            states = {r["state"] for r in status.get("rows", [])}
            self.check(code == 0 and states == {"ok"}, f"status reports ok ({sorted(states)})")
            for host_id in hosts:
                self.read_back(host_id, present=True)
        finally:
            code, _removed = self.write("remove", "--owner", OWNER)
            self.check(code == 0, f"remove exits 0 (exit {code})")
        try:
            for host_id in hosts:
                self.read_back(host_id, present=False)
        finally:
            self.box.forget_project()
        after = self.box.snapshot(paths)
        changed = sorted(path for path in after if after[path] != before.get(path))
        self.check(
            not changed, f"every touched file holds its first content{'' if not changed else ': ' + ', '.join(changed)}"
        )
        print("Smoke passed." if not self.failures else f"Smoke failed: {len(self.failures)} check(s).")
        return 1 if self.failures else 0

    def read_back(self, host_id: str, *, present: bool) -> None:
        agent = AGENTS.get(host_id)
        if agent is None or shutil.which(agent.executable, path=self.box.path) is None:
            print(f"  skip  {host_id}: no installed agent to ask")
            return
        try:
            seen = agent.read(self.box, {SERVER})
        except (AssertionError, OSError, subprocess.TimeoutExpired, ValueError) as exc:
            self.check(False, f"{host_id} answers its read command: {exc}")
            return
        if not present:
            self.check(SERVER not in seen, f"{host_id} no longer loads {SERVER}")
            return
        item = seen.get(SERVER)
        loaded = item is not None and (not agent.connects or item.state == "connected")
        state = "absent" if item is None else f"{item.state} {item.detail}".strip()
        self.check(loaded, f"{host_id} loads {SERVER} ({state})")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tool", type=Path, required=True, help="The installed SetMyVibe executable.")
    parser.add_argument("--apply", action="store_true", help="Apply and remove the demo server.")
    args = parser.parse_args(argv)
    if not args.tool.is_file():
        print(f"{args.tool} does not exist; run make preprod-install")
        return 2
    with tempfile.TemporaryDirectory(prefix="setmyvibe-preprod-") as folder:
        box = RealHome(Path(folder))
        lines = [
            f'owner = "{OWNER}"',
            "",
            "[[mcp]]",
            f'name = "{SERVER}"',
            f"command = {json.dumps(sys.executable)}",
            f"args = [{json.dumps(str(STDIO_SERVER))}]",
            "",
        ]
        box.vibe_path.write_text("\n".join(lines), encoding="utf-8")
        return Smoke(box, args.tool).run(apply=args.apply)


if __name__ == "__main__":
    raise SystemExit(main())
