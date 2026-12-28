from __future__ import annotations

import importlib.metadata
import re
import shutil
import tomllib
from pathlib import Path

import pytest

import setmyvibe

UV = shutil.which("uv")


def test_version_has_one_source() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", setmyvibe.__version__)
    assert importlib.metadata.version("setmyvibe") == setmyvibe.__version__
    pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
    project = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]
    assert "version" not in project and project["dynamic"] == ["version"]


def test_isolation_moves_home(tmp_path: Path) -> None:
    assert Path.home().is_relative_to(tmp_path)


def test_wheel_contains_schema(tmp_path: Path) -> None:
    import subprocess
    import zipfile

    if UV is None:
        pytest.skip("uv is not available")
    root = Path(__file__).resolve().parents[2]
    done = subprocess.run(
        [UV, "build", "--wheel", "--out-dir", str(tmp_path / "dist")],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    (wheel,) = (tmp_path / "dist").glob(f"setmyvibe-{setmyvibe.__version__}-*.whl")
    names = zipfile.ZipFile(wheel).namelist()
    assert "setmyvibe/schema/v2.json" in names and "setmyvibe/py.typed" in names
    assert not [n for n in names if n.endswith(("AGENTS.md", "CLAUDE.md"))]
    assert {"setmyvibe/app.py", "setmyvibe/cli.py", "setmyvibe/mcp.py"} <= set(names)
    assert not [n for n in names if n.split("/")[0] in ("app.py", "cli.py", "mcp.py", "_stackemic_applications")]
    for removed in ("model", "engine", "platform", "strategies", "codecs", "hosts", "surfaces", "testing"):
        assert not [n for n in names if n.startswith(f"setmyvibe/{removed}/")], removed


def test_console_scripts() -> None:
    scripts = {
        e.name: e.value
        for e in importlib.metadata.entry_points(group="console_scripts")
        if e.name.startswith("setmyvibe")
    }
    assert scripts == {
        "setmyvibe": "stackemic.adapters.cli.launcher:main",
        "setmyvibe-mcp": "setmyvibe.entrypoints:serve",
    }


def test_stackemic_entry_points_resolve() -> None:
    apps = {e.name: e.value for e in importlib.metadata.entry_points(group="stackemic.apps")}
    assert apps["setmyvibe"] == "setmyvibe.app:api"
    adapters = {e.name: e.value for e in importlib.metadata.entry_points(group="stackemic.adapter-applications")}
    assert adapters["9-setmyvibe.cli"] == "setmyvibe.cli:cli"
    assert adapters["9-setmyvibe.mcp"] == "setmyvibe.mcp:mcp"
    from setmyvibe import application
    from setmyvibe.entrypoints import native_export

    api = application()
    assert api.name == "setmyvibe"
    assert {e.interface_name for e in api.adapter_application_exports} == {"cli", "mcp"}
    assert native_export("cli") is not None and native_export("mcp") is not None
