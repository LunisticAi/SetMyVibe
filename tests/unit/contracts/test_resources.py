from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import (
    Artifact,
    EnvRef,
    Hook,
    HookEvent,
    Instructions,
    InvalidInputError,
    McpServer,
    RawSetting,
    Setting,
    Skill,
    Transport,
    resource_id,
    resource_kind,
)


def test_mcp_requires_exactly_one_of_command_and_url() -> None:
    with pytest.raises(InvalidInputError):
        McpServer(name="a")
    with pytest.raises(InvalidInputError):
        McpServer(name="a", command="x", url="http://x")


def test_mcp_transport_rules() -> None:
    with pytest.raises(InvalidInputError):
        McpServer(name="a", url="http://x", transport=Transport.STDIO)
    with pytest.raises(InvalidInputError):
        McpServer(name="a", command="x", transport=Transport.HTTP)
    assert McpServer(name="a", command="x").effective_transport is Transport.STDIO
    assert McpServer(name="a", url="http://x").effective_transport is Transport.HTTP
    assert McpServer(name="a", url="http://x", transport=Transport.SSE).effective_transport is Transport.SSE


def test_mcp_name_rule() -> None:
    with pytest.raises(InvalidInputError):
        McpServer(name="-bad", command="x")
    with pytest.raises(InvalidInputError):
        McpServer(name="a b", command="x")


def test_mcp_timeout_positive() -> None:
    with pytest.raises(InvalidInputError):
        McpServer(name="a", command="x", startup_timeout_seconds=0)


def test_mcp_mapping_is_copied() -> None:
    env: dict[str, str | EnvRef] = {"A": "1"}
    server = McpServer(name="a", command="x", env=env)
    env["B"] = "2"
    assert dict(server.env) == {"A": "1"}


def test_skill_source_must_be_absolute() -> None:
    with pytest.raises(InvalidInputError):
        Skill(id="s", source=Path("rel"))


def test_hook_needs_command_or_artifact() -> None:
    with pytest.raises(InvalidInputError):
        Hook(id="h", event=HookEvent.STOP)


def test_hook_artifact_placeholder_needs_star_artifact() -> None:
    with pytest.raises(InvalidInputError):
        Hook(id="h", event=HookEvent.STOP, command=("python", "{artifact}"))
    artifact = Artifact(filename="x.py", content=b"")
    Hook(id="h", event=HookEvent.STOP, command=("python", "{artifact}"), artifacts={"*": artifact})


def test_artifact_filename_rule() -> None:
    with pytest.raises(InvalidInputError):
        Artifact(filename="../x", content=b"")


def test_raw_setting_hosts_must_match_host() -> None:
    with pytest.raises(InvalidInputError):
        RawSetting(host="codex", file="config", selector=("a",), value=1, hosts=("claude",))
    RawSetting(host="codex", file="config", selector=("a",), value=1, hosts=("codex",))


def test_resource_id_per_kind() -> None:
    assert resource_id(McpServer(name="m", command="x")) == "mcp:m"
    assert resource_id(Skill(id="s", source=Path("/x").absolute())) == "skill:s"
    assert resource_id(Hook(id="h", event=HookEvent.STOP, command=("x",))) == "hook:h"
    assert resource_id(Instructions(id="i", content="c")) == "instructions:i"
    assert resource_id(Setting(key="a.b", value=1)) == "setting:a.b"
    raw = RawSetting(host="codex", file="config", selector=("a", 1), value=1)
    assert resource_id(raw) == "raw:codex:config:a/1"
    assert resource_kind(raw).value == "raw"


def test_hosts_filter_rejects_empty_tuple() -> None:
    with pytest.raises(InvalidInputError):
        McpServer(name="m", command="x", hosts=())
