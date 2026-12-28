from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from setmyvibe.contracts import (
    CodecError,
    Hook,
    HostCommandError,
    McpServer,
    Services,
    SetmyvibeError,
    ToolProbe,
    Transport,
    Vibe,
    record_store,
)
from setmyvibe.domains.configuration.contracts import Check, DoctorReport, PendingJournal
from setmyvibe.domains.configuration.operations.ledger import Ledger, LedgerRecord
from setmyvibe.shared.engine.codecs import codec_for


def _config_parses(record: LedgerRecord) -> Check:
    host = record.host_ids[0] if record.host_ids else None
    path = record.path
    if record.strategy == "tree":
        return Check("config-parses", None, f"{path} is a skill folder", host, record.resource_id)
    if not path.exists():
        return Check("config-parses", False, f"{path} does not exist", host, record.resource_id)
    if record.operation in ("write-file", "cli-set") and path.suffix not in (".json", ".jsonc", ".toml", ".md"):
        return Check("config-parses", True, f"{path} exists", host, record.resource_id)
    try:
        codec_for(path)(path.read_bytes())
    except CodecError as exc:
        return Check("config-parses", False, f"{path} does not parse: {exc}", host, record.resource_id)
    return Check("config-parses", True, f"{path} parses", host, record.resource_id)


def _command_found(command: str, probe: ToolProbe) -> bool:
    if Path(command).is_absolute():
        return Path(command).exists()
    return probe.which(command) is not None


def _skill_check(record: LedgerRecord, services: Services) -> Check:
    host = record.host_ids[0] if record.host_ids else None
    path = record.path
    mode = record.hints.get("mode")
    if mode == "symlink":
        target = services.files.link_target(path)
        if target is None or not (target / "SKILL.md").exists():
            return Check("skill-link", False, f"{path} does not link to a skill folder", host, record.resource_id)
        store = record_store(record.hints)
        if store is None:
            detail = f"{path} links into a source folder; apply the vibe again to move it to the skill store"
            return Check("skill-link", False, detail, host, record.resource_id)
        if target != store:
            detail = f"{path} does not link to its store entry {store}"
            return Check("skill-link", False, detail, host, record.resource_id)
        if services.skills.observe(path, store).hash != record.content_hash:
            detail = f"{store} changed since SetMyVibe installed it"
            return Check("skill-link", False, detail, host, record.resource_id)
        return Check("skill-link", True, f"{path} links to {store}", host, record.resource_id)
    if not path.is_dir():
        return Check("skill-link", False, f"{path} does not exist", host, record.resource_id)
    if dict(services.files.tree_files(path, links=True)) != record.hints.get("files"):
        return Check("skill-link", False, f"{path} differs from the installed copy", host, record.resource_id)
    return Check("skill-link", True, f"{path} matches the installed copy", host, record.resource_id)


def run_doctor(
    owner: str | None,
    ledger: Ledger,
    *,
    services: Services,
    live: bool,
    pending: Sequence[PendingJournal] = (),
) -> DoctorReport:
    checks: list[Check] = [
        Check("journal-pending", False, f"{j.path} waits for recovery (scope {j.scope or 'every scope'}, {j.state})")
        for j in pending
    ]
    owners = [owner] if owner is not None else sorted({r.owner for r in ledger.records})
    for name in owners:
        for record in ledger.for_owner(name):
            checks.append(_config_parses(record))
            if record.strategy == "tree":
                checks.append(_skill_check(record, services))
            if record.operation == "write-file" and record.path.suffix == ".py":
                try:
                    compile(record.path.read_text(encoding="utf-8"), str(record.path), "exec")
                    checks.append(Check("artifact-compiles", True, f"{record.path} compiles", None, record.resource_id))
                except (OSError, SyntaxError, ValueError) as exc:
                    checks.append(Check("artifact-compiles", False, f"{record.path}: {exc}", None, record.resource_id))
        registration = ledger.vibes.get(name)
        if registration is None:
            continue
        try:
            vibe = Vibe.from_json(registration.vibe)
        except SetmyvibeError as exc:
            checks.append(Check("vibe-registration", False, str(exc)))
            continue
        for resource in vibe.resources:
            if isinstance(resource, McpServer) and resource.effective_transport is Transport.STDIO and resource.command:
                found = _command_found(resource.command, services.processes)
                detail = f"{resource.command} {'found' if found else 'not found'}"
                checks.append(Check("mcp-command", found, detail, None, f"mcp:{resource.name}"))
                if live:
                    checks.extend(_live_checks(resource, ledger, name, services))
            if isinstance(resource, Hook) and resource.command:
                first = resource.command[0]
                if "{artifact}" not in first:
                    found = _command_found(first, services.processes)
                    checks.append(
                        Check(
                            "hook-command",
                            found,
                            f"{first} {'found' if found else 'not found'}",
                            None,
                            f"hook:{resource.id}",
                        )
                    )
    return DoctorReport(tuple(checks))


def _live_checks(server: McpServer, ledger: Ledger, owner: str, services: Services) -> list[Check]:
    hosts = sorted({h for r in ledger.for_owner(owner) if r.resource_id == f"mcp:{server.name}" for h in r.host_ids})
    results: list[Check] = []
    for host in hosts:
        rid = f"mcp:{server.name}"
        if host != "claude":
            results.append(Check("mcp-live", None, f"no live check for {host}", host, rid))
            continue
        try:
            done = services.processes.run(["claude", "mcp", "get", server.name], timeout=30)
            ok = done.returncode == 0
            results.append(
                Check("mcp-live", ok, "claude mcp get succeeded" if ok else "claude mcp get failed", host, rid)
            )
        except HostCommandError as exc:
            results.append(Check("mcp-live", False, str(exc), host, rid))
    return results
