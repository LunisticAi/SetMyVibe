"""The configuration domain: plan, apply, and remove the configuration of coding agents.

Each endpoint is a use case. It takes the services of the request from `self.ctx`, builds a plan or reads a
state with the operations, and returns a schema 2 result. A write needs the plan_digest of the plan it writes.
This stack owns the ledger, the crash journal, and the locks.
"""

from __future__ import annotations

from typing import Any

from stackemic import GET, POST, BaseModel, Stack

from setmyvibe.contracts import InvalidInputError, Scope, Vibe, VibeDocument
from setmyvibe.domains.configuration.contracts import Plan, RecoveryReport
from setmyvibe.domains.configuration.engine import payloads
from setmyvibe.domains.configuration.engine.guard import check_expected, needs_apply
from setmyvibe.domains.configuration.engine.selection import ScopeName, host_selection, scope_for
from setmyvibe.domains.configuration.operations.applier import apply_plan
from setmyvibe.domains.configuration.operations.doctor import run_doctor
from setmyvibe.domains.configuration.operations.ledger import Ledger
from setmyvibe.domains.configuration.operations.planner import build_plan, build_remove_plan
from setmyvibe.domains.configuration.operations.recovery import Blocking, recover_all
from setmyvibe.domains.configuration.operations.render import render_entries
from setmyvibe.domains.configuration.operations.state import StatePaths
from setmyvibe.domains.configuration.operations.status import owner_status
from setmyvibe.domains.configuration.operations.sync import build_sync_plans
from setmyvibe.shared.engine.hosts.handlers.skills import skill_folder_readers
from setmyvibe.shared.engine.hosts.matrix import render_host_matrix
from setmyvibe.shared.engine.hosts.registry import all_hosts, detect_hosts, get_host
from setmyvibe.shared.engine.vibe_file import (
    reader_for,
    resolve_path,
    user_vibe_path,
    vibe_from_bytes,
    vibe_from_document,
)


class Configuration(Stack(BaseModel)):
    """Plan, apply, and remove the configuration of coding agents."""

    @GET
    def hosts(self, matrix: bool = False) -> dict[str, Any]:
        """Show the detected agents and how SetMyVibe found them.

        Args:
            matrix: Also return the table of what each agent supports.
        """
        detections = detect_hosts(all_hosts(), self.ctx.env, self.ctx.services.processes, versions=not matrix)
        if matrix:
            return payloads.detections_payload(detections, matrix=render_host_matrix(all_hosts()))
        return payloads.detections_payload(detections)

    @GET
    def skill_folders(self, scope: ScopeName = "user", project: str | None = None) -> dict[str, Any]:
        """Show each skill folder of the scope with the agents that read it, in host order. Writes nothing.

        Agents that read one folder share every skill installed there.

        Args:
            scope: user, project, or local (Claude Code personal project settings).
            project: The project folder. Default: the folder of the caller.
        """
        folders = skill_folder_readers(
            all_hosts(),
            scope=Configuration._scope(self, scope, project),
            env=self.ctx.env,
            probe=self.ctx.services.processes,
        )
        return payloads.skill_folders_payload(folders)

    @GET
    def plan(
        self,
        host: list[str] | None = None,
        scope: ScopeName = "user",
        project: str | None = None,
        vibe: VibeDocument | None = None,
        vibe_file: str | None = None,
        take_over: list[str] | None = None,
    ) -> dict[str, Any]:
        """Show the changes that apply would make. The result holds plan_digest.

        The plan itself writes nothing, but an interrupted apply of the same scope is finished or undone first.
        The plan reads the files that the vibe names.

        Args:
            host: An agent id, or installed, or all. Repeat it for several agents.
            scope: user, project, or local (Claude Code personal project settings).
            project: The project folder. Default: the folder of the caller.
            vibe: The vibe as one JSON value. Default: the vibe file.
            vibe_file: The vibe file. Default: the user vibe file.
            take_over: A resource id to overwrite on purpose, for example mcp:name.
        """
        built = Configuration._plan_vibe(self, host, scope, project, vibe, vibe_file, take_over)
        return payloads.plan_payload("plan", built, applied=False)

    @GET
    def render(
        self, host: str, vibe: VibeDocument, scope: ScopeName = "user", project: str | None = None
    ) -> dict[str, Any]:
        """Show the entry that one agent keeps for each MCP server of the vibe, in that agent's own shape. Writes nothing.

        The entry does not depend on what is installed or running: it is the entry of the agent's configuration file.
        The values are not redacted.

        Args:
            host: The agent id.
            vibe: The vibe as one JSON value, with MCP servers only.
            scope: user, project, or local (Claude Code personal project settings).
            project: The project folder. Default: the folder of the caller.
        """
        chosen = get_host(all_hosts(), host)
        entries = render_entries(
            Configuration._vibe(self, vibe, None),
            chosen,
            scope=Configuration._scope(self, scope, project),
            env=self.ctx.env,
        )
        return payloads.render_payload(chosen.id, chosen.display_name, entries)

    @POST
    def apply(
        self,
        host: list[str] | None = None,
        scope: ScopeName = "user",
        project: str | None = None,
        vibe: VibeDocument | None = None,
        vibe_file: str | None = None,
        take_over: list[str] | None = None,
        expect: str | None = None,
    ) -> dict[str, Any]:
        """Apply the vibe. Without expect, return the plan and write nothing. With expect equal to the plan_digest of that plan, write it.

        Args:
            host: An agent id, or installed, or all. Repeat it for several agents.
            scope: user, project, or local (Claude Code personal project settings).
            project: The project folder. Default: the folder of the caller.
            vibe: The vibe as one JSON value. Default: the vibe file.
            vibe_file: The vibe file. Default: the user vibe file.
            take_over: A resource id to overwrite on purpose, for example mcp:name.
            expect: The plan_digest of the plan to write.
        """
        built = Configuration._plan_vibe(self, host, scope, project, vibe, vibe_file, take_over)
        preview = payloads.plan_payload("apply", built, applied=False)
        if expect is None:
            return preview
        check_expected(expect, str(preview["plan_digest"]), [built])
        result = Configuration._write(self, built)
        if not needs_apply(built):
            return preview
        return payloads.plan_payload("apply", built, str(result.log_path), applied=True)

    @GET
    def status(self, owner: str, scope: ScopeName | None = None, project: str | None = None) -> dict[str, Any]:
        """Show ok, drift, missing, or conflict for each resource of an owner, and the journals that wait for recovery.

        An interrupted apply is finished or undone first, when that is possible.

        Args:
            owner: The owner name of the vibe.
            scope: Show only this scope: user, project, or local. Default: every scope.
            project: The project folder of a project or local scope. Default: the folder of the caller.
        """
        key = Configuration._scope(self, scope, project).key() if scope is not None else None
        report = Configuration._recover(self, "none")
        ledger = Ledger.load(StatePaths(self.ctx.env))
        rows = [r for r in owner_status(owner, ledger, services=self.ctx.services) if key is None or r.scope == key]
        pending = [j for j in report.pending if key is None or j.scope in ("", key)]
        return payloads.status_payload(rows, pending)

    @GET
    def doctor(self, owner: str | None = None, live: bool = False) -> dict[str, Any]:
        """Check the recorded resources. The result field ok is false when a check fails.

        An interrupted apply is finished or undone first, when that is possible.

        Args:
            owner: The owner name of the vibe.
            live: Also ask the host CLIs.
        """
        report = Configuration._recover(self, "none")
        ledger = Ledger.load(StatePaths(self.ctx.env))
        return payloads.doctor_payload(
            run_doctor(owner, ledger, services=self.ctx.services, live=live, pending=report.pending)
        )

    @POST
    def remove(
        self,
        owner: str,
        host: list[str] | None = None,
        scope: ScopeName = "user",
        project: str | None = None,
        take_over: list[str] | None = None,
        expect: str | None = None,
    ) -> dict[str, Any]:
        """Remove everything an owner applied. Without expect, return the plan and write nothing.

        Args:
            owner: The owner name of the vibe.
            host: An agent id, or installed, or all. Repeat it for several agents.
            scope: user, project, or local (Claude Code personal project settings).
            project: The project folder. Default: the folder of the caller.
            take_over: A resource id to overwrite on purpose, for example mcp:name.
            expect: The plan_digest of the plan to write.
        """
        chosen = Configuration._scope(self, scope, project)
        Configuration._recover(self, chosen.key())
        env = self.ctx.env
        built = build_remove_plan(
            owner,
            hosts=all_hosts(),
            selection=host_selection(host, "all"),
            scope=chosen,
            take_over=tuple(take_over or ()),
            ledger=Ledger.load(StatePaths(env)),
            env=env,
            services=self.ctx.services,
        )
        preview = payloads.plan_payload("remove", built, applied=False)
        if expect is None or not built.changes:
            return preview
        check_expected(expect, str(preview["plan_digest"]), [built])
        result = Configuration._write(self, built)
        return payloads.plan_payload("remove", built, str(result.log_path), applied=True)

    @POST
    def recover(self) -> dict[str, Any]:
        """Finish or undo an interrupted apply."""
        return payloads.recover_payload(recover_all(env=self.ctx.env, services=self.ctx.services))

    @POST
    def sync(self, expect: str | None = None) -> dict[str, Any]:
        """Apply known vibes to agents that appeared after the last apply. Without expect, return the plans and write nothing.

        Args:
            expect: The plan_digest of the plan to write.
        """
        Configuration._recover(self)
        env, services = self.ctx.env, self.ctx.services
        plans = build_sync_plans(Ledger.load(StatePaths(env)), hosts=all_hosts(), env=env, services=services)
        preview = payloads.sync_payload(plans, False)
        if expect is None or not plans:
            return preview
        check_expected(expect, str(preview["plan_digest"]), plans)
        for built in plans:
            Configuration._write(self, built)
        return payloads.sync_payload(plans, True)

    def _scope(self, scope: ScopeName, project: str | None) -> Scope:
        return scope_for(scope, project, workspace=self.ctx.workspace, home=self.ctx.env.home)

    def _recover(self, blocking: Blocking = "all") -> RecoveryReport:
        return recover_all(env=self.ctx.env, services=self.ctx.services, blocking=blocking)

    def _placed_skill_folders(self) -> frozenset[str]:
        """The location keys of the skill folders that SetMyVibe placed, for the mirroring stack."""
        ledger = Ledger.load(StatePaths(self.ctx.env))
        return frozenset(record.location().key() for record in ledger.records if record.strategy == "tree")

    def _write(self, built: Plan) -> Any:
        env, services = self.ctx.env, self.ctx.services
        return apply_plan(
            built,
            hosts=all_hosts(),
            env=env,
            services=services,
            recover=lambda: recover_all(env=env, services=services, blocking=built.scope.key()),
        )

    def _vibe(self, vibe: VibeDocument | None, vibe_file: str | None) -> Vibe:
        env, services = self.ctx.env, self.ctx.services
        if vibe is not None and vibe_file is not None:
            raise InvalidInputError("Pass vibe or vibe_file, not both.")
        if vibe is not None:
            return vibe_from_document(vibe, base=self.ctx.workspace, home=env.home, read=reader_for(services.files))
        path = resolve_path(vibe_file, home=env.home, base=self.ctx.workspace) if vibe_file else user_vibe_path(env)
        return vibe_from_bytes(services.files.read_bytes(path), path, home=env.home, read=reader_for(services.files))

    def _plan_vibe(
        self,
        host: list[str] | None,
        scope: ScopeName,
        project: str | None,
        vibe: VibeDocument | None,
        vibe_file: str | None,
        take_over: list[str] | None,
    ) -> Plan:
        chosen = Configuration._scope(self, scope, project)
        Configuration._recover(self, chosen.key())
        env = self.ctx.env
        return build_plan(
            Configuration._vibe(self, vibe, vibe_file),
            hosts=all_hosts(),
            selection=host_selection(host, "installed"),
            scope=chosen,
            take_over=tuple(take_over or ()),
            ledger=Ledger.load(StatePaths(env)),
            env=env,
            services=self.ctx.services,
        )
