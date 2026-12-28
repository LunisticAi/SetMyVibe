from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from setmyvibe.contracts import CliSpec, Env, HostCommandError
from setmyvibe.integrations import processes
from setmyvibe.integrations.processes import Processes
from tests.conftest import FakeCli


def run_cli(spec: CliSpec, env: Env) -> None:
    Processes(env).run_cli(spec)


def _env() -> Env:
    path = str(Path(sys.executable).parent)
    return Env(os="linux", home=Path("/h"), vars={"PATH": path}, cwd=Path("/"))


def test_run_captures_output() -> None:
    exe = Path(sys.executable).name
    done = Processes(_env()).run([exe, "-c", "print('ok')"])
    assert done.returncode == 0 and done.stdout.strip() == "ok"


def test_run_timeout_raises() -> None:
    exe = Path(sys.executable).name
    with pytest.raises(HostCommandError, match="timed out"):
        Processes(_env()).run([exe, "-c", "import time; time.sleep(5)"], timeout=0.5)


def test_run_missing_executable_raises() -> None:
    with pytest.raises(HostCommandError, match="not found"):
        Processes(_env()).run(["definitely-not-a-tool"])


def test_which_uses_env_path() -> None:
    assert Processes(_env()).which(Path(sys.executable).name) is not None
    empty = Env(os="linux", home=Path("/h"), vars={"PATH": ""}, cwd=Path("/"))
    assert Processes(empty).which(Path(sys.executable).name) is None


def _tool(folder: Path, name: str = "tool") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    exe = folder / name
    exe.write_text("#!/bin/sh\n", encoding="utf-8")
    exe.chmod(0o755)
    return exe


def _which(path: str, name: str = "tool") -> Path | None:
    return Processes(Env(os="linux", home=Path("/h"), vars={"PATH": path}, cwd=Path("/"))).which(name)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX executable bits")
def test_which_ignores_relative_path_entries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _tool(tmp_path)
    _tool(tmp_path / "bin")
    monkeypatch.chdir(tmp_path)
    assert _which(os.pathsep.join(["", ".", "bin"])) is None
    assert _which(os.pathsep.join([".", str(tmp_path / "bin")])) == tmp_path / "bin" / "tool"
    assert _which(str(tmp_path), "./tool") is None


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX executable bits")
def test_which_never_searches_the_current_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    on_path = _tool(tmp_path / "bin")
    _tool(tmp_path / "cwd")
    monkeypatch.chdir(tmp_path / "cwd")
    real = shutil.which

    def windows_which(cmd: str, path: str | None = None) -> str | None:
        # Windows searches the current folder before PATH for a bare name.
        if not os.path.dirname(cmd) and Path(cmd).exists():
            return os.path.join(os.curdir, cmd)
        return real(cmd, path=path)

    monkeypatch.setattr(processes.shutil, "which", windows_which)
    assert _which(str(on_path.parent)) == on_path
    assert _which(str(tmp_path / "elsewhere")) is None


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX executable bits")
def test_which_adds_the_endings_of_windows(tmp_path: Path) -> None:
    # npm installs a shell script without an ending beside the .cmd file; Windows cannot start the script.
    _tool(tmp_path)
    _tool(tmp_path, "tool.cmd")
    _tool(tmp_path, "tool.CMD")
    variables = {"PATH": str(tmp_path), "PATHEXT": ".EXE;.CMD"}
    probe = Processes(Env(os="windows", home=Path("/h"), vars=variables, cwd=Path("/")))
    assert probe.which("tool") == tmp_path / "tool.CMD"
    assert probe.which("tool.cmd") == tmp_path / "tool.cmd"
    assert probe.which(str(tmp_path / "tool")) == tmp_path / "tool.CMD"
    assert probe.which("missing") is None


def test_system_probe_exists(tmp_path: Path) -> None:
    probe = Processes(_env())
    assert probe.exists(tmp_path)
    assert not probe.exists(tmp_path / "nope")


def _env_for(tmp_path: Path) -> Env:
    import os

    return Env(os="linux", home=tmp_path / "home", vars=dict(os.environ), cwd=tmp_path)


def _add(name: str, value: object) -> CliSpec:
    return CliSpec(argv=("claude", "mcp", "add-json", "--scope", "user", name, json.dumps(value)))


def _remove(name: str) -> CliSpec:
    return CliSpec(argv=("claude", "mcp", "remove", "--scope", "user", name))


def test_add_get_remove_round_trip(tmp_path: Path, fake_cli: FakeCli) -> None:
    env = _env_for(tmp_path)
    run_cli(_add("s", {"type": "stdio", "command": "x"}), env)
    data = json.loads((tmp_path / "home" / ".claude.json").read_text())
    # Like Claude Code, the fake stores an empty "args" list for a stdio server without one.
    assert data["mcpServers"]["s"] == {"type": "stdio", "command": "x", "args": []}
    run_cli(CliSpec(argv=("claude", "mcp", "get", "s")), env)
    run_cli(_remove("s"), env)
    with pytest.raises(HostCommandError):
        run_cli(CliSpec(argv=("claude", "mcp", "get", "s")), env)


def test_add_existing_name_fails(tmp_path: Path, fake_cli: FakeCli) -> None:
    env = _env_for(tmp_path)
    run_cli(_add("s", {}), env)
    with pytest.raises(HostCommandError, match="already exists"):
        run_cli(_add("s", {}), env)


def test_injected_failure_raises_host_command_error(tmp_path: Path, fake_cli: FakeCli) -> None:
    fake_cli.fail_on("add-json")
    with pytest.raises(HostCommandError, match="injected failure"):
        run_cli(_add("s", {}), _env_for(tmp_path))
    assert not (tmp_path / "home" / ".claude.json").exists()


def test_calls_are_recorded(tmp_path: Path, fake_cli: FakeCli) -> None:
    run_cli(_add("s", {}), _env_for(tmp_path))
    calls = fake_cli.calls()
    assert calls[0]["argv"][:3] == ["claude", "mcp", "add-json"]  # type: ignore[index]


def test_error_message_hides_value(tmp_path: Path, fake_cli: FakeCli) -> None:
    env = _env_for(tmp_path)
    run_cli(_add("s", {"env": {"T": "s3cr3t"}}), env)
    with pytest.raises(HostCommandError) as info:
        run_cli(_add("s", {"env": {"T": "s3cr3t"}}), env)
    assert "s3cr3t" not in str(info.value)


def test_local_scope_uses_cwd(tmp_path: Path, fake_cli: FakeCli) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    env = _env_for(tmp_path)
    run_cli(CliSpec(argv=("claude", "mcp", "add-json", "--scope", "local", "s", "{}"), cwd=project), env)
    data = json.loads((tmp_path / "home" / ".claude.json").read_text())
    assert data["projects"][project.as_posix()]["mcpServers"]["s"] == {}
