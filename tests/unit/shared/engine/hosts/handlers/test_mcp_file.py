from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import EnvRef, JsonValue, McpServer, Operation, Strategy
from setmyvibe.shared.engine.hosts.base import Unsupported
from setmyvibe.shared.engine.hosts.handlers.mcp_file import McpInFile
from tests.fakes.ctx import make_ctx
from tests.fakes.host import FAKE, NAME_RE, decode, encode


def test_target_location_and_value(tmp_path: Path) -> None:
    ctx = make_ctx(FAKE, tmp_path)
    server = McpServer(name="s", command="srv", args=("a",), env={"T": EnvRef("T")})
    (target,) = FAKE.mcp.targets(server, ctx)
    assert target.location.strategy is Strategy.FILE
    assert target.location.path == tmp_path / "home" / ".fake" / "config.jsonc"
    assert target.location.selector == ("servers", "s")
    assert target.operation is Operation.SET
    assert target.value == {"command": "srv", "args": ["a"], "env": {"T": "${T}"}}
    assert target.shell_command == "srv a"


def test_host_options_merge_last(tmp_path: Path) -> None:
    ctx = make_ctx(FAKE, tmp_path)
    server = McpServer(name="s", command="srv", host_options={"fake": {"exposure": "direct", "command": "override"}})
    (target,) = FAKE.mcp.targets(server, ctx)
    assert target.value == {"command": "override", "args": [], "exposure": "direct"}


def test_shell_command_comes_from_the_merged_entry(tmp_path: Path) -> None:
    ctx = make_ctx(FAKE, tmp_path)
    options = {"fake": {"command": "other", "args": ["--flag"]}}
    (target,) = FAKE.mcp.targets(McpServer(name="s", command="srv", args=("a",), host_options=options), ctx)
    assert target.shell_command == "other --flag"
    listed: dict[str, dict[str, JsonValue]] = {"fake": {"command": ["node", "x.js"]}}
    (target,) = FAKE.mcp.targets(McpServer(name="s", command="srv", host_options=listed), ctx)
    assert target.shell_command == "node x.js"


def test_http_has_no_shell_command(tmp_path: Path) -> None:
    (target,) = FAKE.mcp.targets(McpServer(name="h", url="https://x.invalid"), make_ctx(FAKE, tmp_path))
    assert target.shell_command is None


def test_bad_name_blocked(tmp_path: Path) -> None:
    ctx = make_ctx(FAKE, tmp_path)
    support = FAKE.mcp.supports(McpServer(name="bad.name", command="x"), ctx)
    assert not support.ok and "bad.name" in (support.reason or "")


def test_unsupported_propagates(tmp_path: Path) -> None:
    def refuse(server: McpServer, ctx: object) -> tuple[None, tuple[str, ...]]:
        raise Unsupported("Fake refuses everything")

    handler = McpInFile(lambda ctx: tmp_path / "c.json", lambda n: ("s", n), refuse, decode, NAME_RE, ("s",))  # type: ignore[arg-type]
    with pytest.raises(Unsupported, match="refuses"):
        handler.targets(McpServer(name="s", command="x"), make_ctx(FAKE, tmp_path))


def test_listing_and_decode(tmp_path: Path) -> None:
    handler = FAKE.mcp
    assert isinstance(handler, McpInFile)
    path, selector = handler.listing(make_ctx(FAKE, tmp_path))
    assert path.name == "config.jsonc" and selector == ("servers",)
    decoded = handler.decode("s", {"command": "x", "args": ["a"], "env": {"T": "${T}", "L": "1"}})
    assert decoded == McpServer(name="s", command="x", args=("a",), env={"T": EnvRef("T"), "L": "1"})
    assert encode  # the encoder stays importable for host tests
