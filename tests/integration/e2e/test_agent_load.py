"""The real agents load what setmyvibe applied: instructions, skills, hooks, and plugin artifacts."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from setmyvibe.shared.engine.hosts.base import Host
from setmyvibe.shared.engine.hosts.registry import all_hosts
from tests.integration.e2e.agents import AGENTS, LOAD_CHECKS, live_path
from tests.integration.e2e.mcp_http import McpHttpServer
from tests.integration.e2e.sandbox import HTTP_HEADER, OWNER, TOKEN, Sandbox, VibeSpec, scope_args

CASES = [
    (host, scope)
    for host in all_hosts()
    if host.id in LOAD_CHECKS
    for scope in ("user", "project", *host.variants)
    if any(scope in probe.scopes for probe in LOAD_CHECKS[host.id])
]
IDS = [f"{host.id}-{scope}" for host, scope in CASES]


@pytest.mark.live
@pytest.mark.timeout(300)
@pytest.mark.parametrize(("host", "scope"), CASES, ids=IDS)
def test_agent_loads_applied_config(host: Host, scope: str, tmp_path: Path) -> None:
    probes = [p for p in LOAD_CHECKS[host.id] if scope in p.scopes]
    path = live_path()
    if shutil.which(probes[0].argv[0], path=path) is None:
        pytest.skip(f"{probes[0].argv[0]} is not on PATH")
    box = Sandbox(tmp_path / "box", path)
    box.seed(host)
    where = scope_args(scope, box.project)
    select = ["--host", host.id, "--vibe-file", str(box.vibe_path), *where]
    remove = ["remove", "--owner", OWNER, "--host", host.id, *where]
    with McpHttpServer(HTTP_HEADER, TOKEN) as http:
        box.write_vibe(VibeSpec(http_url=http.url))
        box.write("apply", *select)
        agent = AGENTS.get(host.id)
        if agent is not None:
            agent.trust(box)
        for probe in probes:
            for stale in box.marks.glob("*"):
                stale.unlink()
            result = box.agent(list(probe.argv), timeout=probe.timeout, extra_env=dict(probe.env))
            probe.check(box, result)
        hook_probes = [p for p in probes if any(k.value == "hook" for k in p.kinds)]
        if hook_probes:
            box.write(*remove)
            for stale in box.marks.glob("*"):
                stale.unlink()
            box.agent(list(hook_probes[0].argv), timeout=hook_probes[0].timeout, extra_env=dict(hook_probes[0].env))
            assert list(box.marks.glob("*")) == []


def test_declared_verification_matches_checks() -> None:
    from setmyvibe.contracts import ResourceKind
    from setmyvibe.shared.engine.hosts.base import Verification
    from tests.conformance.schemas import TARGETS
    from tests.integration.e2e.agents import SKILL_READERS

    for host in all_hosts():
        expected: dict[ResourceKind, Verification] = {}
        if host.id in AGENTS:
            expected[ResourceKind.MCP] = Verification.AGENT
        if host.id in SKILL_READERS:
            expected[ResourceKind.SKILL] = Verification.AGENT
        for probe in LOAD_CHECKS.get(host.id, ()):
            for kind in probe.kinds:
                expected[kind] = Verification.AGENT
        for target in TARGETS:
            if target.host_id == host.id:
                expected.setdefault(target.kind, Verification.SCHEMA)
        assert dict(host.verified) == expected, host.id
