from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import InvalidInputError, ResourceKind
from setmyvibe.integrations.processes import Processes
from setmyvibe.shared.engine.hosts.base import (
    Detect,
    Host,
    UnsupportedHandler,
    detect_host,
    shell_command,
)
from tests.conftest import FakeCli
from tests.fakes.ctx import make_env
from tests.fakes.host import FAKE
from tests.fakes.probe import FakeProbe
from tests.fakes.services import current_env


def test_detect_on_path(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    detection = detect_host(FAKE, env, FakeProbe(executables={"fakehost"}), versions=False)
    assert detection.installed and detection.configurable and detection.executable == Path("/fake/bin/fakehost")
    assert detection.version is None
    assert "fakehost found on PATH" in detection.reasons[0]


def test_detect_by_install_path(tmp_path: Path) -> None:
    exe = tmp_path / "app" / "fakehost"
    from dataclasses import replace

    custom = replace(FAKE, detect=Detect(executables=("nothere",), install_paths=lambda env: (exe,)))
    probe = FakeProbe(existing={exe})
    detection = detect_host(custom, make_env(tmp_path), probe, versions=False)
    assert detection.installed and detection.executable == exe


def test_configurable_by_config_root(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    (env.home / ".fake").mkdir()
    detection = detect_host(FAKE, env, FakeProbe(), versions=False)
    assert not detection.installed and detection.configurable


def test_not_configurable(tmp_path: Path) -> None:
    detection = detect_host(FAKE, make_env(tmp_path), FakeProbe(), versions=False)
    assert not detection.installed and not detection.configurable
    assert "No fakehost executable found" in detection.reasons[0]


def test_version_with_fake_cli(tmp_path: Path, fake_cli: FakeCli) -> None:
    import os
    from dataclasses import replace

    host = replace(FAKE, detect=Detect(executables=("codex",)))
    env = current_env()
    assert os.environ["PATH"]
    detection = detect_host(host, env, Processes(env), versions=True)
    assert detection.version == "codex 0.0.0-fake"


def test_version_skipped_for_other_executables(tmp_path: Path, fake_cli: FakeCli) -> None:
    from dataclasses import replace

    host = replace(FAKE, detect=Detect(executables=("codex",), version_executables=("other",)))
    env = current_env()
    assert detect_host(host, env, Processes(env), versions=True).version is None


def test_shell_command_posix_and_windows() -> None:
    assert shell_command(["a b", "c"], "linux") == "'a b' c"
    assert shell_command(["a b", "c"], "windows") == '"a b" c'


def test_host_id_rule() -> None:
    with pytest.raises(InvalidInputError):
        _bad_host()


def _bad_host() -> Host:
    from dataclasses import replace

    return replace(FAKE, id="Bad Id")


def test_unsupported_handler_blocks() -> None:
    handler = UnsupportedHandler(ResourceKind.HOOK, "no hooks here")
    assert handler.decode("x", None) is None
