from __future__ import annotations

from pathlib import Path

from setmyvibe.contracts import USER, Env, Scope, ToolProbe
from setmyvibe.shared.engine.hosts.base import Host, HostContext
from tests.fakes.probe import FakeProbe


def make_env(tmp_path: Path, vars: dict[str, str] | None = None, os_name: str = "linux") -> Env:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    return Env(os=os_name, home=home, vars=vars or {}, cwd=tmp_path)  # type: ignore[arg-type]


def make_ctx(
    host: Host,
    tmp_path: Path,
    *,
    scope: Scope = USER,
    owner: str = "o",
    probe: ToolProbe | None = None,
    vars: dict[str, str] | None = None,
    os_name: str = "linux",
) -> HostContext:
    env = make_env(tmp_path, vars, os_name)
    return HostContext(
        host=host,
        env=env,
        scope=scope,
        owner=owner,
        root=host.root(env),
        probe=probe or FakeProbe(),
    )
