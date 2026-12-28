from __future__ import annotations

# Public test kit: fake host CLI, fake home, sample resources, and the host contract.
import json
import os
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from setmyvibe.contracts import (
    USER,
    Artifact,
    Env,
    EnvRef,
    Hook,
    HookEvent,
    Instructions,
    McpServer,
    Resource,
    ResourceKind,
    Scope,
    ScopeKind,
    Setting,
    Skill,
    Vibe,
)
from setmyvibe.domains.configuration.contracts import ChangeStatus, Plan
from setmyvibe.domains.configuration.operations.applier import apply_plan
from setmyvibe.domains.configuration.operations.ledger import Ledger
from setmyvibe.domains.configuration.operations.planner import build_plan, build_remove_plan
from setmyvibe.domains.configuration.operations.recovery import recover_all
from setmyvibe.domains.configuration.operations.state import StatePaths
from setmyvibe.shared.engine.codecs import codec_for
from setmyvibe.shared.engine.hosts.base import Host
from tests.fakes.services import current_env, real_services

if TYPE_CHECKING:
    import pytest

FAKECLI = Path(__file__).with_name("fakecli.py")
ALL_TOOLS = ("claude", "codex", "opencode", "pi", "cursor-agent", "code")
# A child process with a replaced environment needs these on Windows: cmd.exe runs the .cmd fake CLI.
SYSTEM_VARIABLES = ("SYSTEMROOT", "COMSPEC", "PATHEXT", "TEMP", "TMP", "TMPDIR", "WINDIR")


def system_variables() -> dict[str, str]:
    """The system variables of this process that a replaced child environment must keep."""
    return {name: os.environ[name] for name in SYSTEM_VARIABLES if name in os.environ}


def install_fake_cli(bin_dir: Path, tools: Sequence[str], python: str) -> None:
    bin_dir.mkdir(parents=True, exist_ok=True)
    for tool in tools:
        shim = bin_dir / tool
        shim.write_text(f'#!/bin/sh\nexec "{python}" "{FAKECLI}" {tool} "$@"\n', encoding="utf-8")
        os.chmod(shim, 0o755)
        (bin_dir / f"{tool}.cmd").write_text(f'@"{python}" "{FAKECLI}" {tool} %*\r\n', encoding="utf-8")


class FakeHome:
    """A throwaway home folder with the fake host CLIs on PATH and fixture files copied in."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fixtures: Path | None = None) -> None:
        self.root = tmp_path / "fakehome"
        self.root.mkdir(parents=True, exist_ok=True)
        self.project = self.root / "project"
        self.project.mkdir(exist_ok=True)
        monkeypatch.setenv("HOME", str(self.root))
        monkeypatch.setenv("USERPROFILE", str(self.root))
        monkeypatch.setenv("APPDATA", str(self.root / "AppData" / "Roaming"))
        monkeypatch.setenv("LOCALAPPDATA", str(self.root / "AppData" / "Local"))
        monkeypatch.setenv("SETMYVIBE_STATE_DIR", str(tmp_path / "fake-state"))
        monkeypatch.setenv("SETMYVIBE_CONFIG_DIR", str(tmp_path / "fake-config"))
        monkeypatch.setenv("SETMYVIBE_DATA_DIR", str(tmp_path / "fake-data"))
        for name in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "XDG_CONFIG_HOME", "PI_CODING_AGENT_DIR", "COPILOT_HOME"):
            monkeypatch.delenv(name, raising=False)
        bin_dir = tmp_path / "fake-bin"
        install_fake_cli(bin_dir, ALL_TOOLS, sys.executable)
        monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))
        monkeypatch.setenv("SETMYVIBE_FAKE_CLI_LOG", str(tmp_path / "fake-cli.log"))
        if fixtures is not None:
            if (fixtures / "user").is_dir():
                shutil.copytree(fixtures / "user", self.root, dirs_exist_ok=True)
            if (fixtures / "project").is_dir():
                shutil.copytree(fixtures / "project", self.project, dirs_exist_ok=True)

    def env(self) -> Env:
        return current_env()

    def snapshot(self) -> dict[str, bytes]:
        result: dict[str, bytes] = {}
        for path in sorted(self.root.rglob("*")):
            relative = path.relative_to(self.root).as_posix()
            if path.is_symlink():
                result[relative + "@link"] = os.readlink(path).encode()
            elif path.is_file():
                result[relative] = path.read_bytes()
        return result


def sample_resources(skill_source: Path) -> tuple[Resource, ...]:
    skill_source.mkdir(parents=True, exist_ok=True)
    (skill_source / "SKILL.md").write_text(
        "---\nname: smv-skill\ndescription: Contract sample\n---\nBody\n", encoding="utf-8"
    )
    return (
        McpServer(
            name="smv-stdio",
            command="smv-server",
            args=("--flag",),
            env={"LEVEL": "info", "TOKEN": EnvRef("TOKEN")},
        ),
        McpServer(name="smv-bare", command="smv-bare"),
        McpServer(name="smv-http", url="https://example.invalid/mcp", headers={"X-Trace": "1"}),
        Skill(id="smv-skill", source=skill_source),
        Hook(
            id="smv-hook",
            event=HookEvent.USER_PROMPT_SUBMIT,
            command=("python", "{artifact}"),
            artifacts={
                "*": Artifact(filename="smv_hook.py", content=b"print('ok')\n"),
                "opencode": Artifact(filename="smv.ts", content=b"export default {}\n"),
                "pi": Artifact(filename="smv.ts", content=b"export default function () {}\n"),
            },
        ),
        Instructions(id="smv-rules", content="Use setmyvibe."),
    )


class _Runner:
    def __init__(self, host: Host, env: Env) -> None:
        self.host = host
        self.env = env
        self.paths = StatePaths(env)
        self.services = real_services(env)

    def plan(self, vibe: Vibe, scope: Scope) -> Plan:
        return build_plan(
            vibe,
            hosts=(self.host,),
            selection=[self.host.id],
            scope=scope,
            take_over=(),
            ledger=Ledger.load(self.paths),
            env=self.env,
            services=self.services,
        )

    def remove_plan(self, owner: str, scope: Scope) -> Plan:
        return build_remove_plan(
            owner,
            hosts=(self.host,),
            selection=[self.host.id],
            scope=scope,
            take_over=(),
            ledger=Ledger.load(self.paths),
            env=self.env,
            services=self.services,
        )

    def apply(self, plan: Plan) -> None:
        apply_plan(
            plan,
            hosts=(self.host,),
            env=self.env,
            services=self.services,
            recover=lambda: recover_all(env=self.env, services=self.services),
        )


def _scope_count(host: Host) -> int:
    return 2 + len(host.variants)


def _scopes(host: Host, project: Path) -> list[Scope]:
    scopes = [USER, Scope(kind=ScopeKind.PROJECT, project=project)]
    scopes.extend(Scope(kind=ScopeKind.PROJECT, project=project, variant=v) for v in host.variants)
    return scopes


def _comparable(snapshot: dict[str, bytes]) -> dict[str, object]:
    result: dict[str, object] = {}
    for name, data in snapshot.items():
        if name.endswith(".claude.json"):
            result[name] = json.loads(data)
        else:
            result[name] = data
    return result


def _equal_snapshots(before: dict[str, bytes], after: dict[str, bytes]) -> bool:
    return _comparable(before) == _comparable(after)


class HostContract:
    """Subclass as `class TestMyHost(HostContract)` and set `host` and `fixtures`."""

    host: ClassVar[Host]
    fixtures: ClassVar[Path]
    typed_settings: ClassVar[tuple[Setting, ...]] = ()

    def _vibe(self, tmp_path: Path) -> Vibe:
        resources = (*sample_resources(tmp_path / "skill-src"), *self.typed_settings)
        return Vibe(owner="smv-contract", resources=resources)

    def test_fixture_files_round_trip(self) -> None:
        checked = 0
        for path in sorted(self.fixtures.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in (".json", ".jsonc", ".toml", ".md"):
                continue
            data = path.read_bytes()
            assert codec_for(path)(data).render() == data, path
            checked += 1
        assert checked > 0

    def test_apply_twice_is_stable(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        for index in range(_scope_count(self.host)):
            home = FakeHome(tmp_path / f"s{index}", monkeypatch, self.fixtures)
            scope = _scopes(self.host, home.project)[index]
            runner = _Runner(self.host, home.env())
            vibe = self._vibe(tmp_path / f"s{index}")
            first = runner.plan(vibe, scope)
            runner.apply(first)
            second = runner.plan(vibe, scope)
            allowed = {ChangeStatus.KEEP, ChangeStatus.BLOCKED}
            assert {c.status for c in second.changes} <= allowed, [
                (c.resource_id, c.status.value, c.reason) for c in second.changes
            ]
            after_first = home.snapshot()
            runner.apply(second)
            assert home.snapshot() == after_first

    def test_remove_restores_bytes(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        for index in range(_scope_count(self.host)):
            home = FakeHome(tmp_path / f"r{index}", monkeypatch, self.fixtures)
            scope = _scopes(self.host, home.project)[index]
            runner = _Runner(self.host, home.env())
            vibe = self._vibe(tmp_path / f"r{index}")
            before = home.snapshot()
            runner.apply(runner.plan(vibe, scope))
            runner.apply(runner.remove_plan("smv-contract", scope))
            after = home.snapshot()
            skill_src = {k for k in after if "skill-src" in k}
            for key in skill_src:
                after.pop(key)
            assert _equal_snapshots(before, after), index

    def test_mcp_decode_inverts_encode(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        home = FakeHome(tmp_path, monkeypatch, self.fixtures)
        runner = _Runner(self.host, home.env())
        vibe = self._vibe(tmp_path)
        plan = runner.plan(vibe, USER)
        servers = {r.name: r for r in vibe.resources if isinstance(r, McpServer)}
        for change in plan.changes:
            if change.kind is not ResourceKind.MCP or change.status is ChangeStatus.BLOCKED:
                continue
            server = servers[change.resource_id.split(":", 1)[1]]
            decoded = self.host.mcp.decode(server.name, change.after)
            if decoded is None:
                continue
            assert isinstance(decoded, McpServer)
            assert (decoded.name, decoded.command, decoded.url) == (server.name, server.command, server.url)
            assert decoded.args == server.args
            assert dict(decoded.env) == dict(server.env)
            assert dict(decoded.headers) == dict(server.headers)

    def test_blocked_reasons_are_sentences(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        home = FakeHome(tmp_path, monkeypatch, self.fixtures)
        runner = _Runner(self.host, home.env())
        for scope in _scopes(self.host, home.project):
            plan = runner.plan(self._vibe(tmp_path), scope)
            for change in plan.blocked:
                reason = change.reason or ""
                assert reason and reason == reason.rstrip(), change.resource_id
                assert reason[0].isupper() or reason.startswith(self.host.display_name), reason


__all__ = [
    "ALL_TOOLS",
    "SYSTEM_VARIABLES",
    "FakeHome",
    "HostContract",
    "install_fake_cli",
    "sample_resources",
    "system_variables",
]
