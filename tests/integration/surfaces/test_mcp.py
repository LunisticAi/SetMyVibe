from __future__ import annotations

import asyncio
import json
import os
import sys
from typing import Any

import pytest
from fastmcp import Client
from fastmcp.client.transports import StdioTransport
from fastmcp.exceptions import ToolError

from setmyvibe.entrypoints import native_export
from setmyvibe.exposure import MCP_COMMANDS
from tests.integration.surfaces.cli import write_plan
from tests.integration.surfaces.helpers import home, make_codex_configurable, write_vibe

mcp = native_export("mcp")

READ_ONLY = {"hosts", "skill_folders", "plan", "status", "doctor"}
DESTRUCTIVE = {"apply", "remove", "recover", "sync"}
SECRET = "value-of-the-environment"
SECRET_VIBE = """
[[mcp]]
name = "local"
command = "demo-server"
env = { TOKEN = { env = "DEMO_SECRET" } }

[[mcp]]
name = "remote"
url = "https://example.invalid/mcp"
headers = { Authorization = { env = "DEMO_SECRET" } }
"""


def _data(result: Any) -> dict[str, Any]:
    data = result.structured_content if result.structured_content is not None else json.loads(result.content[0].text)
    return data.get("result", data) if set(data) == {"result"} else data  # type: ignore[no-any-return]


def test_tools_and_read_only_hints() -> None:
    async def go() -> dict[str, Any]:
        async with Client(mcp) as client:
            return {t.name: t for t in await client.list_tools()}

    tools = asyncio.run(go())
    assert set(tools) == set(MCP_COMMANDS)
    # render returns values as written, so no agent gets it as a tool.
    assert "render" not in tools
    for name, tool in tools.items():
        hint = tool.annotations.read_only_hint if tool.annotations else None
        assert (hint is True) == (name in READ_ONLY)
        destructive = tool.annotations.destructive_hint if tool.annotations else None
        assert (destructive is True) == (name in DESTRUCTIVE)


def test_no_read_only_tool_returns_a_value_of_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_SECRET", SECRET)
    make_codex_configurable()
    write_vibe(SECRET_VIBE)
    write_plan("apply", "--host", "all")
    document = {"mcp": [{"name": "asked", "command": "demo-server", "env": {"K": {"env": "DEMO_SECRET"}}}]}
    calls: dict[str, list[dict[str, Any]]] = {
        "hosts": [{}, {"matrix": True}],
        "skill_folders": [{}],
        "plan": [{"host": ["all"]}, {"host": ["all"], "vibe": document}],
        "status": [{"owner": "default"}],
        "doctor": [{}, {"live": True}],
    }

    async def go() -> list[str]:
        async with Client(mcp) as client:
            hinted = [t.name for t in await client.list_tools() if t.annotations and t.annotations.read_only_hint]
            assert set(hinted) == set(calls)
            return [
                json.dumps(_data(await client.call_tool(name, arguments)))
                for name in hinted
                for arguments in calls[name]
            ]

    for output in asyncio.run(go()):
        assert SECRET not in output


def test_apply_over_mcp_needs_the_digest() -> None:
    make_codex_configurable()
    write_vibe()

    async def go() -> None:
        async with Client(mcp) as client:
            preview = _data(await client.call_tool("apply", {}))
            assert preview["applied"] is False
            assert not (home() / ".codex" / "config.toml").exists()
            done = _data(await client.call_tool("apply", {"expect": preview["plan_digest"]}))
            assert done["applied"] is True

    asyncio.run(go())
    assert (home() / ".codex" / "config.toml").exists()


def test_error_over_mcp_carries_the_code() -> None:
    make_codex_configurable()
    write_vibe()

    async def go() -> None:
        async with Client(mcp) as client:
            with pytest.raises(ToolError, match="stale_plan"):
                await client.call_tool("apply", {"expect": "0" * 64})

    asyncio.run(go())


def test_stdio_server_uses_the_caller_home(configuration: Any) -> None:
    transport = StdioTransport(
        command=sys.executable,
        args=["-c", "from setmyvibe.entrypoints import serve; serve()"],
        env=dict(os.environ),
    )

    async def go() -> dict[str, Any]:
        async with Client(transport) as client:
            return _data(await client.call_tool("hosts", {}))

    payload = asyncio.run(go())
    roots = {d["host_id"]: d["config_root"] for d in payload["detections"]}
    expected = {d["host_id"]: d["config_root"] for d in configuration.hosts()["detections"]}
    assert roots == expected
