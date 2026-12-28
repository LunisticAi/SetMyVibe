"""One case series for every host adapter, through the real CLI process.

Each case runs the same steps for one host and one scope in a sandbox home:
plan, apply, read back, apply again, update, crash and recover, and remove.
The fake mode drives the fake host CLIs and always runs. The live mode drives
the real agents (SETMYVIBE_LIVE=1) and then asks each agent which MCP servers
it loaded, before and after remove.
"""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from setmyvibe.contracts import EnvRef, McpServer, Value
from setmyvibe.shared.engine.hosts.base import Host
from setmyvibe.shared.engine.hosts.registry import all_hosts
from tests.fakes.home import ALL_TOOLS, install_fake_cli
from tests.integration.e2e.agents import AGENTS, Agent, live_path
from tests.integration.e2e.mcp_http import McpHttpServer
from tests.integration.e2e.sandbox import (
    HTTP_HEADER,
    INLINING_HOSTS,
    OWNER,
    TOKEN,
    Sandbox,
    VibeSpec,
    decoded_servers,
    scope_args,
)

CASES = [(host, scope) for host in all_hosts() for scope in ("user", "project", *host.variants)]
IDS = [f"{host.id}-{scope}" for host, scope in CASES]


def _system_path() -> list[str]:
    if os.name == "nt":
        root = os.environ.get("SYSTEMROOT", r"C:\Windows")
        return [str(Path(sys.executable).parent), root + r"\System32", root]
    return [str(Path(sys.executable).parent), "/usr/bin", "/bin"]


def _table(changes: list[dict[str, Any]]) -> list[tuple[str, str, str | None]]:
    return [(c["resource_id"], c["status"], c["reason"]) for c in changes]


def _stored(values: Mapping[str, Value], inlined: Mapping[str, str] | None) -> dict[str, Value]:
    """The values that the agent stores: an agent without environment-variable syntax stores each resolved value."""
    if inlined is None:
        return dict(values)
    return {key: inlined[value.name] if isinstance(value, EnvRef) else value for key, value in values.items()}


def _same_server(actual: McpServer, desired: McpServer, inlined: Mapping[str, str] | None = None) -> None:
    assert (actual.name, actual.command, actual.args, actual.url) == (
        desired.name,
        desired.command,
        desired.args,
        desired.url,
    )
    assert dict(actual.env) == _stored(desired.env, inlined)
    assert dict(actual.headers) == _stored(desired.headers, inlined)


def run_series(box: Sandbox, host: Host, scope: str, spec: VibeSpec, agent: Agent | None) -> None:
    box.seed(host)
    vibe = box.write_vibe(spec)
    desired = {r.name: r for r in vibe.resources if isinstance(r, McpServer)}
    where = scope_args(scope, box.project)
    select = ["--host", host.id, "--vibe-file", str(box.vibe_path), *where]
    remove = ["remove", "--owner", OWNER, "--host", host.id, *where]

    # 1. The plan creates each resource, or blocks it with a reason.
    changes = box.json("plan", *select)["changes"]
    assert {c["status"] for c in changes} <= {"create", "blocked"}, _table(changes)
    for change in changes:
        if change["status"] == "blocked":
            assert change["reason"] and change["reason"] == change["reason"].strip(), change
    created = [c for c in changes if c["status"] == "create"]
    created_mcp = {c["resource_id"].split(":", 1)[1] for c in created if c["kind"] == "mcp"}
    mcp_changes = [c for c in changes if c["kind"] == "mcp"]
    if mcp_changes and all(c["status"] == "blocked" for c in mcp_changes):
        # The host has no MCP file at this scope; the other kinds still run the series.
        assert not created_mcp
    else:
        assert {"smv-plain", "smv-bare"} <= created_mcp, _table(changes)
    tracked = {Path(c["location"]["path"]) for c in created}
    before = box.snapshot(tracked)

    # 2. Apply writes each entry in the format of the agent.
    assert box.write("apply", *select)["applied"] is True
    decoded = decoded_servers(host, created)
    assert set(decoded) == created_mcp
    for name, server in decoded.items():
        _same_server(server, desired[name], box.env() if host.id in INLINING_HOSTS else None)
    rows = box.json("status", "--owner", OWNER)["rows"]
    assert rows and {r["state"] for r in rows} == {"ok"}, rows

    # 3. A second apply changes nothing.
    applied = box.snapshot(tracked)
    again = box.json("plan", *select)["changes"]
    assert {c["status"] for c in again} <= {"keep", "blocked"}, _table(again)
    assert box.write("apply", *select)["applied"] is False
    assert box.snapshot(tracked) == applied

    # 4. A changed resource updates only its own entry.
    box.write_vibe(replace(spec, plain_args=("--updated",)))
    statuses = {c["resource_id"]: c["status"] for c in box.json("plan", *select)["changes"]}
    assert statuses.pop("mcp:smv-plain") == ("update" if created_mcp else "blocked")
    assert set(statuses.values()) <= {"keep", "blocked"}, statuses
    box.write("apply", *select)
    if created_mcp:
        assert decoded_servers(host, created)["smv-plain"].args[-1] == "--updated"
    updated = box.snapshot(tracked)

    # 5. A crash in the middle of apply leaves a journal; recover undoes it.
    if created_mcp:  # without MCP the series has no pending change to crash on
        box.write_vibe(spec)
        digest = box.json("plan", *select)["plan_digest"]
        crashed = box.run("apply", *select, "--expect", digest, extra_env={"SETMYVIBE_TEST_CRASH_AT": "commit-0-after"})
        assert crashed.returncode == 97, (crashed.stdout, crashed.stderr)
        assert [r["action"] for r in box.json("recover")["recovered"]] == ["rolled-back"]
        assert box.snapshot(tracked) == updated

    # 6. Remove restores every file as it was before the first apply.
    box.write(*remove)
    assert box.snapshot(tracked) == before

    if agent is None:
        return
    # 7. The real agent loads what apply wrote, and no longer sees it after remove.
    if not created_mcp:
        return
    agent.trust(box)
    box.write("apply", *select)
    seen = agent.read(box, created_mcp)
    assert set(seen) == created_mcp, (seen, created_mcp)
    for item in seen.values():
        assert item.where in (None, scope), item
        if agent.connects:
            assert item.state == "connected", item
    box.write(*remove)
    assert agent.read(box, created_mcp) == {}


@pytest.mark.parametrize(("host", "scope"), CASES, ids=IDS)
def test_series_with_fake_clis(host: Host, scope: str, tmp_path: Path) -> None:
    bin_dir = tmp_path / "fake-bin"
    install_fake_cli(bin_dir, ALL_TOOLS, sys.executable)
    box = Sandbox(tmp_path / "box", os.pathsep.join([str(bin_dir), *_system_path()]))
    run_series(box, host, scope, VibeSpec(http_url="http://127.0.0.1:9/mcp"), None)


@pytest.mark.live
@pytest.mark.parametrize(("host", "scope"), CASES, ids=IDS)
def test_series_with_real_agents(host: Host, scope: str, tmp_path: Path) -> None:
    agent = AGENTS.get(host.id)
    if agent is None:
        pytest.skip(f"No verified read command for {host.display_name}")
    if agent.scopes is not None and scope not in agent.scopes:
        pytest.skip(f"The read command of {host.display_name} does not cover the {scope} scope")
    path = live_path()
    if shutil.which(agent.executable, path=path) is None:
        pytest.skip(f"{agent.executable} is not on PATH")
    box = Sandbox(tmp_path / "box", path)
    with McpHttpServer(HTTP_HEADER, TOKEN) as http:
        run_series(box, host, scope, VibeSpec(http_url=http.url), agent)


@pytest.mark.live
def test_detect_installed_agents(tmp_path: Path) -> None:
    path = live_path()
    by_id = {h.id: h for h in all_hosts()}
    for detection in Sandbox(tmp_path / "box", path).json("hosts")["detections"]:
        names = by_id[detection["host_id"]].detect.executables
        if any(shutil.which(name, path=path) for name in names):
            assert detection["installed"], detection
