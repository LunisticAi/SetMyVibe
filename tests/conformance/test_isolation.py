"""No test reaches a real settings folder: every host path of the test environment is in the temporary home."""

from __future__ import annotations

import ast
import os
import sys
from pathlib import Path

import pytest

from setmyvibe.contracts import USER, Env
from setmyvibe.shared.engine.hosts.base import HostContext
from setmyvibe.shared.engine.hosts.registry import all_hosts
from tests.fakes.home import FakeHome
from tests.fakes.probe import FakeProbe
from tests.fakes.services import account_home
from tests.fakes.world import World
from tests.integration.e2e.sandbox import Sandbox

PLATFORMS = ("linux", "darwin", "win32")


def _assert_isolated(variables: dict[str, str], platform: str, home: Path, cwd: Path) -> None:
    for name in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"):
        assert Path(variables.get(name, "")).is_relative_to(home), name
    env = Env.from_mapping(variables, platform=platform, home=home, cwd=cwd)
    for host in all_hosts():
        root = host.root(env)
        ctx = HostContext(host=host, env=env, scope=USER, owner="o", root=root, probe=FakeProbe())
        for path in (root, *host.files(ctx).values(), *host.write_roots(ctx)):
            assert path.is_relative_to(home), (host.id, str(path))


@pytest.mark.parametrize("platform", PLATFORMS)
def test_the_shared_fixture_keeps_every_host_in_the_temporary_home(platform: str, tmp_path: Path) -> None:
    _assert_isolated(dict(os.environ), platform, tmp_path / "home", tmp_path)


@pytest.mark.parametrize("platform", PLATFORMS)
def test_a_fake_home_keeps_every_host_in_its_folder(
    platform: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = FakeHome(tmp_path, monkeypatch)
    _assert_isolated(dict(os.environ), platform, home.root, tmp_path)


@pytest.mark.parametrize("platform", PLATFORMS)
def test_a_sandbox_keeps_every_host_in_its_home(platform: str, tmp_path: Path) -> None:
    box = Sandbox(tmp_path / "box", str(Path(sys.executable).parent))
    _assert_isolated(box.env(), platform, box.home, tmp_path)


@pytest.mark.skipif(account_home() is None, reason="the system has no account record")
def test_a_helper_refuses_the_real_home(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(account_home()))
    with pytest.raises(RuntimeError, match="real home folder"):
        World([])


def _calls_at_import(tree: ast.Module) -> list[int]:
    """The lines that call an environment helper when Python loads the module, before any fixture moves HOME."""
    found: list[int] = []
    pending: list[ast.AST] = list(tree.body)
    while pending:
        node = pending.pop()
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            continue
        if isinstance(node, ast.Call) and ast.unparse(node.func).split(".")[-1] in {"current_env", "real_services"}:
            found.append(node.lineno)
        pending.extend(ast.iter_child_nodes(node))
    return found


def test_no_test_module_reads_the_environment_at_import() -> None:
    tests = Path(__file__).resolve().parents[1]
    modules = sorted(path for pattern in ("test_*.py", "conftest.py") for path in tests.rglob(pattern))
    assert len(modules) > 50
    assert [
        f"{path.relative_to(tests)}:{line}"
        for path in modules
        for line in _calls_at_import(ast.parse(path.read_text(encoding="utf-8")))
    ] == []
