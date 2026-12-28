from __future__ import annotations

from collections.abc import Collection, Sequence
from pathlib import Path

from setmyvibe.contracts import USER, Env, FilesystemPort, Scope, Services, ToolProbe, Vibe
from setmyvibe.domains.configuration.contracts import ApplyResult, Plan
from setmyvibe.domains.configuration.operations.applier import apply_plan
from setmyvibe.domains.configuration.operations.ledger import Ledger
from setmyvibe.domains.configuration.operations.planner import build_plan, build_remove_plan
from setmyvibe.domains.configuration.operations.recovery import recover_all
from setmyvibe.domains.configuration.operations.state import StatePaths
from setmyvibe.shared.engine.hosts.base import Host
from setmyvibe.shared.engine.hosts.registry import HostSelection
from tests.fakes.services import current_env, services_with


class World:
    def __init__(
        self,
        hosts: Sequence[Host],
        probe: ToolProbe | None = None,
        *,
        files: FilesystemPort | None = None,
        failing_skills: bool = False,
    ) -> None:
        self.hosts = tuple(hosts)
        self._probe = probe
        self._files = files
        self._failing_skills = failing_skills
        self.paths = StatePaths(self.env)

    @property
    def env(self) -> Env:
        return current_env()

    @property
    def services(self) -> Services:
        return services_with(self.env, probe=self._probe, files=self._files, failing_skills=self._failing_skills)

    @property
    def home(self) -> Path:
        return self.env.home

    def ledger(self) -> Ledger:
        return Ledger.load(self.paths)

    def plan(
        self,
        vibe: Vibe,
        *,
        selection: HostSelection = "all",
        scope: Scope = USER,
        take_over: Collection[str] = (),
    ) -> Plan:
        return build_plan(
            vibe,
            hosts=self.hosts,
            selection=selection,
            scope=scope,
            take_over=take_over,
            ledger=self.ledger(),
            env=self.env,
            services=self.services,
        )

    def remove_plan(
        self,
        owner: str,
        *,
        selection: HostSelection = "all",
        scope: Scope = USER,
        take_over: Collection[str] = (),
    ) -> Plan:
        return build_remove_plan(
            owner,
            hosts=self.hosts,
            selection=selection,
            scope=scope,
            take_over=take_over,
            ledger=self.ledger(),
            env=self.env,
            services=self.services,
        )

    def apply(self, plan: Plan) -> ApplyResult:
        services = self.services
        return apply_plan(
            plan,
            hosts=self.hosts,
            env=self.env,
            services=services,
            recover=lambda: recover_all(env=self.env, services=services, blocking=plan.scope.key()),
        )

    def snapshot(self, folders: bool = False) -> dict[str, bytes]:
        result: dict[str, bytes] = {}
        for path in sorted(self.home.rglob("*")):
            if path.is_dir() and not path.is_symlink():
                if folders:
                    result[path.relative_to(self.home).as_posix() + "/"] = b""
            elif path.is_file() and not path.is_symlink():
                result[path.relative_to(self.home).as_posix()] = path.read_bytes()
            elif path.is_symlink():
                result[path.relative_to(self.home).as_posix() + "@link"] = str(path.readlink()).encode()
        return result
