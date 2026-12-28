"""End-to-end checks of the surfaces that the adapter series does not reach.

- The setmyvibe MCP server (setmyvibe-mcp) runs under each real agent: setmyvibe registers itself, and the agent
  connects to it over stdio.
- mirror (the mirroring stack) copies the servers that setmyvibe wrote into Claude Code to every other agent: the
  mirrored vibe file applies, the target files decode to the same servers, and the real agents load them.
- sync and doctor (the configuration stack) follow an agent that appears after the first apply.
"""

from __future__ import annotations

import os
import shutil
import sys
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from setmyvibe.contracts import EnvRef, McpServer
from setmyvibe.shared.engine.hosts.registry import all_hosts
from setmyvibe.shared.engine.secrets import looks_secret
from tests.fakes.home import ALL_TOOLS, install_fake_cli
from tests.integration.e2e.agents import AGENTS, Agent, live_path
from tests.integration.e2e.mcp_http import McpHttpServer
from tests.integration.e2e.sandbox import HTTP_HEADER, INLINING_HOSTS, OWNER, TOKEN, Sandbox, VibeSpec, decoded_servers

HOSTS = {h.id: h for h in all_hosts()}
SERVE = "from setmyvibe.entrypoints import serve; serve()"
MCP_OWNER = "smv-self"
MIRROR_TARGETS = ("codex", "opencode", "pi", "copilot", "cursor")
SERVERS = {"smv-stdio", "smv-plain", "smv-bare", "smv-http"}


def _system_path(*first: Path) -> str:
    return os.pathsep.join([*(str(p) for p in first), str(Path(sys.executable).parent), "/usr/bin", "/bin"])


def _live_agent(host_id: str) -> Agent:
    agent = AGENTS.get(host_id)
    if agent is None:
        pytest.skip(f"No verified read command for {HOSTS[host_id].display_name}")
    if shutil.which(agent.executable, path=live_path()) is None:
        pytest.skip(f"{agent.executable} is not on PATH")
    return agent


def _changes(payload: dict[str, Any]) -> list[dict[str, Any]]:
    changes: list[dict[str, Any]] = payload["changes"]
    return changes


# --- the MCP server under real agents -------------------------------------------------------------------------


@pytest.mark.live
@pytest.mark.parametrize("host_id", sorted(AGENTS))
def test_mcp_server_serves_a_real_agent(host_id: str, tmp_path: Path) -> None:
    agent = _live_agent(host_id)
    box = Sandbox(tmp_path / "box", live_path())
    vibe = box.vibe_dir / "self.toml"
    vibe.write_text(
        "\n".join(
            [
                f'owner = "{MCP_OWNER}"',
                "[[mcp]]",
                'name = "setmyvibe"',
                f"command = {_quoted(sys.executable)}",
                f'args = ["-c", {_quoted(SERVE)}]',
                "startup_timeout_seconds = 60",
                "",
            ]
        ),
        encoding="utf-8",
    )
    assert box.write("apply", "--host", host_id, "--vibe-file", str(vibe))["applied"] is True
    seen = agent.read(box, {"setmyvibe"})
    assert set(seen) == {"setmyvibe"}, seen
    if agent.connects:
        assert seen["setmyvibe"].state == "connected", seen["setmyvibe"]
    box.write("remove", "--owner", MCP_OWNER, "--host", host_id)
    assert agent.read(box, {"setmyvibe"}) == {}


def _quoted(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


# --- mirror ----------------------------------------------------------------------------------------------------


def _mirror_series(box: Sandbox, target: str, http_url: str, agent: Agent | None) -> None:
    box.seed(HOSTS["claude"])
    box.write_vibe(VibeSpec(http_url=http_url))
    claude = box.write("apply", "--host", "claude", "--vibe-file", str(box.vibe_path))
    assert claude["applied"] is True
    source = decoded_servers(HOSTS["claude"], _changes(claude))
    assert set(source) >= SERVERS, set(source)

    mirrored = box.root / "mirrored.toml"
    result = box.json("mirror", "--from", "claude", "--to", target, "--write", str(mirrored))
    assert result["vibe_file"] == str(mirrored)
    data = tomllib.loads(mirrored.read_text(encoding="utf-8"))
    assert {m["name"] for m in data["mcp"]} >= SERVERS  # the seeded Claude Code fixture adds its own servers
    assert all(m.get("hosts") == [target] for m in data["mcp"]), data["mcp"]

    applied = box.write("apply", "--host", target, "--vibe-file", str(mirrored))
    assert applied["applied"] is True
    mcp = [c for c in _changes(applied) if c["kind"] == "mcp"]
    assert {c["status"] for c in mcp} <= {"create", "blocked"}, mcp
    assert all(c["reason"] for c in mcp if c["status"] == "blocked"), mcp
    created = {c["resource_id"].split(":", 1)[1] for c in mcp if c["status"] == "create"} & SERVERS
    assert "smv-plain" in created, mcp
    copied = decoded_servers(HOSTS[target], _changes(applied))
    for name in created:
        _same_shape(copied[name], source[name], box.env() if target in INLINING_HOSTS else None)

    if agent is not None:
        seen = agent.read(box, created)
        assert set(seen) == created, (seen, created)
        if agent.connects:
            assert {item.state for item in seen.values()} == {"connected"}, seen
    box.write("remove", "--owner", str(data["owner"]), "--host", target)
    box.write("remove", "--owner", OWNER, "--host", "claude")
    if agent is not None:
        assert agent.read(box, created) == {}


def _same_shape(copy: McpServer, original: McpServer, inlined: Mapping[str, str] | None) -> None:
    """mirror keeps the command, arguments, URL, and plain values, and turns every secret into a reference.

    An agent without environment-variable syntax stores the value of the reference (`inlined` holds the environment).
    """
    assert (copy.command, copy.args, copy.url) == (original.command, original.args, original.url)
    assert set(copy.env) == set(original.env)
    assert set(copy.headers) == set(original.headers)
    for values, source in ((copy.env, original.env), (copy.headers, original.headers)):
        for key, value in values.items():
            if isinstance(source[key], EnvRef) or looks_secret(key, str(source[key])):
                if inlined is None:
                    assert isinstance(value, EnvRef), copy
                else:
                    assert isinstance(value, str) and value in inlined.values(), copy
            else:
                assert value == source[key], copy


@pytest.mark.parametrize("target", MIRROR_TARGETS)
def test_mirror_with_fake_clis(target: str, tmp_path: Path) -> None:
    bin_dir = tmp_path / "fake-bin"
    install_fake_cli(bin_dir, ALL_TOOLS, sys.executable)
    box = Sandbox(tmp_path / "box", _system_path(bin_dir))
    _mirror_series(box, target, "http://127.0.0.1:9/mcp", None)


@pytest.mark.live
@pytest.mark.parametrize("target", MIRROR_TARGETS)
def test_mirror_with_real_agents(target: str, tmp_path: Path) -> None:
    _live_agent("claude")
    agent = _live_agent(target)
    box = Sandbox(tmp_path / "box", live_path())
    with McpHttpServer(HTTP_HEADER, TOKEN) as http:
        _mirror_series(box, target, http.url, agent)


# --- sync and doctor -------------------------------------------------------------------------------------------


def test_sync_and_doctor_follow_a_new_agent(tmp_path: Path) -> None:
    bin_dir = tmp_path / "fake-bin"
    install_fake_cli(bin_dir, ("claude",), sys.executable)
    box = Sandbox(tmp_path / "box", _system_path(bin_dir))
    box.write_vibe(VibeSpec(http_url="http://127.0.0.1:9/mcp"))
    first = box.write("apply", "--vibe-file", str(box.vibe_path))
    # An agent in a system folder, such as /Applications/Cursor.app, is found without PATH and gets the setup too.
    assert first["applied"] is True and "claude" in first["hosts"] and "codex" not in first["hosts"], first["hosts"]
    assert box.json("sync")["plans"] == []

    (box.home / ".codex").mkdir()
    preview = box.json("sync")
    assert preview["applied"] is False and [p["hosts"] for p in preview["plans"]] == [["codex"]]
    assert not (box.home / ".codex" / "config.toml").exists()
    stale = box.run("sync", "--expect", "0" * 64)
    assert stale.returncode == 1 and "stale_plan" in stale.stdout, (stale.stdout, stale.stderr)

    done = box.json("sync", "--expect", preview["plan_digest"])
    assert done["applied"] is True
    codex = decoded_servers(HOSTS["codex"], done["plans"][0]["changes"])
    assert set(codex) == SERVERS
    assert box.json("sync")["plans"] == []

    doctor = box.json("doctor", "--owner", OWNER)
    assert doctor["ok"] is True, [c for c in doctor["checks"] if c["ok"] is False]
    rows = box.json("status", "--owner", OWNER)["rows"]
    assert rows and {r["state"] for r in rows} == {"ok"}, rows

    config = box.home / ".codex" / "config.toml"
    healthy = config.read_bytes()
    config.write_text("this = = broken\n", encoding="utf-8")
    assert box.json("doctor", "--owner", OWNER)["ok"] is False
    config.write_bytes(healthy)

    box.write("remove", "--owner", OWNER)
    assert box.json("status", "--owner", OWNER)["rows"] == []
