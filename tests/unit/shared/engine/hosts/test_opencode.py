from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from setmyvibe.contracts import Artifact, EnvRef, Hook, HookEvent, McpServer, Setting, Skill
from setmyvibe.shared.engine.hosts.base import Unsupported
from setmyvibe.shared.engine.hosts.opencode import OPENCODE, config_file, root
from tests.fakes.ctx import make_ctx, make_env
from tests.fakes.probe import FakeProbe


def test_root_honors_xdg_config_home(tmp_path: Path) -> None:
    assert root(make_env(tmp_path)) == tmp_path / "home" / ".config" / "opencode"
    assert root(make_env(tmp_path, {"XDG_CONFIG_HOME": str(tmp_path / "x")})) == tmp_path / "x" / "opencode"


def test_encode_local_and_remote(tmp_path: Path) -> None:
    ctx = make_ctx(OPENCODE, tmp_path)
    local = McpServer(name="s", command="srv", args=("a", "b"), cwd="/w", env={"T": EnvRef("T"), "L": "1"})
    (target,) = OPENCODE.mcp.targets(local, ctx)
    assert target.value == {
        "type": "local",
        "command": ["srv", "a", "b"],
        "environment": {"T": "{env:T}", "L": "1"},
        "cwd": "/w",
    }
    assert target.location.selector == ("mcp", "servers", "s")
    (remote,) = OPENCODE.mcp.targets(McpServer(name="h", url="https://x.invalid", headers={"A": "1"}), ctx)
    assert remote.value == {"type": "remote", "url": "https://x.invalid", "headers": {"A": "1"}}


def test_disabled_and_startup_timeout(tmp_path: Path) -> None:
    ctx = make_ctx(OPENCODE, tmp_path)
    server = McpServer(name="s", command="x", enabled=False, startup_timeout_seconds=30)
    (target,) = OPENCODE.mcp.targets(server, ctx)
    assert target.value == {"type": "local", "command": ["x"], "disabled": True, "timeout": {"startup": 30000}}


def test_both_config_files_blocked(tmp_path: Path) -> None:
    folder = tmp_path / "home" / ".config" / "opencode"
    probe = FakeProbe(existing={folder / "opencode.json", folder / "opencode.jsonc"})
    ctx = make_ctx(OPENCODE, tmp_path, probe=probe)
    with pytest.raises(Unsupported, match="Both opencode.json and opencode.jsonc exist"):
        config_file(ctx)
    with pytest.raises(Unsupported):
        OPENCODE.mcp.targets(McpServer(name="s", command="x"), ctx)


def test_new_config_file_is_opencode_json(tmp_path: Path) -> None:
    ctx = make_ctx(OPENCODE, tmp_path)
    assert config_file(ctx).name == "opencode.json"
    folder = tmp_path / "home" / ".config" / "opencode"
    commented = make_ctx(OPENCODE, tmp_path, probe=FakeProbe(existing={folder / "opencode.jsonc"}))
    assert config_file(commented).name == "opencode.jsonc"


def test_skills_write_agents_and_read_three_roots(tmp_path: Path) -> None:
    (target,) = OPENCODE.skills.targets(Skill(id="s", source=tmp_path / "src"), make_ctx(OPENCODE, tmp_path))
    assert target.location.path == tmp_path / "home" / ".agents" / "skills" / "s"
    assert len(target.reads) == 3 and target.reads[-1] == tmp_path / "home" / ".agents" / "skills"


def test_command_hook_blocked_and_artifact_hook_path(tmp_path: Path) -> None:
    ctx = make_ctx(OPENCODE, tmp_path)
    assert not OPENCODE.hooks.supports(Hook(id="h", event=HookEvent.STOP, command=("x",)), ctx).ok
    hook = Hook(id="h", event=HookEvent.STOP, artifacts={"opencode": Artifact(filename="p.ts", content=b"x")})
    (target,) = OPENCODE.hooks.targets(hook, ctx)
    assert target.location.path == tmp_path / "home" / ".config" / "opencode" / "plugins" / "o-h.ts"


def test_typed_setting_instructions(tmp_path: Path) -> None:
    ctx = make_ctx(OPENCODE, tmp_path)
    targets = OPENCODE.settings.targets(Setting(key="opencode.instructions", value=["a.md", "b.md"]), ctx)
    assert [t.value for t in targets] == ["a.md", "b.md"]
    assert targets[0].location.selector == ("instructions",)
    assert replace(OPENCODE).id == "opencode"


def test_decode_remote_header_reference() -> None:
    raw = {"type": "remote", "url": "https://x.invalid", "headers": {"A": "{env:TOKEN}", "B": "1"}}
    server = OPENCODE.mcp.decode("h", raw)
    assert isinstance(server, McpServer)
    assert dict(server.headers) == {"A": EnvRef("TOKEN"), "B": "1"}


def test_hook_without_artifact_reason(tmp_path: Path) -> None:
    with pytest.raises(Unsupported, match="OpenCode hooks need an OpenCode plugin artifact"):
        OPENCODE.hooks.targets(Hook(id="h", event=HookEvent.STOP, command=("x",)), make_ctx(OPENCODE, tmp_path))
