from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import setmyvibe
from setmyvibe.exposure import COMMANDS
from tests.integration.surfaces.cli import run, run_console_script
from tests.integration.surfaces.helpers import home, write_vibe


def test_help_lists_every_command() -> None:
    code, out = run("--help")
    assert code == 0
    for name in (*COMMANDS, "version"):
        assert name in out


def test_version() -> None:
    code, out = run("version")
    assert code == 0 and json.loads(out) == {"version": setmyvibe.__version__}


def test_bad_scope_is_a_usage_error() -> None:
    assert run("plan", "--scope", "nope")[0] == 2


def test_console_script_runs_in_the_caller_environment(configuration: Any, runtime_root: Path) -> None:
    done = run_console_script("hosts", runtime_root=runtime_root)
    assert done.returncode == 0, done.stderr
    roots = {d["host_id"]: d["config_root"] for d in json.loads(done.stdout)["detections"]}
    expected = {d["host_id"]: d["config_root"] for d in configuration.hosts()["detections"]}
    assert roots == expected


def test_console_script_keeps_the_environment_of_each_caller(runtime_root: Path, tmp_path: Path) -> None:
    first = run_console_script("hosts", runtime_root=runtime_root)
    assert first.returncode == 0, first.stderr
    other = tmp_path / "other-home"
    other.mkdir()
    second = run_console_script("hosts", runtime_root=runtime_root, env={"HOME": str(other), "USERPROFILE": str(other)})
    assert second.returncode == 0, second.stderr
    claude = [
        {d["host_id"]: d["config_root"] for d in json.loads(done.stdout)["detections"]}["claude"]
        for done in (first, second)
    ]
    folder = other.as_posix() + "/"  # The output writes each path with "/", also on Windows.
    assert not claude[0].startswith(folder) and claude[1].startswith(folder), claude


@pytest.mark.parametrize(
    ("project_argument", "vibe_argument", "base"),
    [(".", "my.toml", "caller"), ("~/repo", "~/my.toml", "home")],
)
def test_console_script_reads_paths_from_the_side_of_the_caller(
    project_argument: str, vibe_argument: str, base: str, tmp_path: Path, runtime_root: Path
) -> None:
    caller = tmp_path / "caller"
    project, vibe_folder = (caller, caller) if base == "caller" else (home() / "repo", home())
    for folder in (caller, project):
        folder.mkdir(exist_ok=True)
    (vibe_folder / "my.toml").write_text(
        '[[mcp]]\nname = "mine"\ncommand = "demo-server"\nhosts = ["claude"]\n', encoding="utf-8"
    )
    done = run_console_script(
        *("plan", "--scope", "project", "--host", "claude"),
        *("--project", project_argument, "--vibe-file", vibe_argument),
        runtime_root=runtime_root,
        cwd=caller,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    changes = json.loads(done.stdout)["changes"]
    assert [change["resource_id"] for change in changes] == ["mcp:mine"]
    assert changes[0]["location"]["path"].startswith(project.resolve().as_posix() + "/")


def test_cli_project_scope_uses_the_caller_folder(tmp_path: Path, runtime_root: Path) -> None:
    project = tmp_path / "caller"
    project.mkdir()
    write_vibe('[[mcp]]\nname = "demo"\ncommand = "demo-server"\nhosts = ["claude"]\n')
    done = run_console_script("plan", "--scope", "project", "--host", "claude", runtime_root=runtime_root, cwd=project)
    assert done.returncode == 0, done.stderr
    paths = [change["location"]["path"] for change in json.loads(done.stdout)["changes"]]
    assert paths and all(path.startswith(project.resolve().as_posix() + "/") for path in paths)
