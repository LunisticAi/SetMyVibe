from __future__ import annotations

import json
import os
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

_CLEARED = (
    "CLAUDE_CONFIG_DIR",
    "CODEX_HOME",
    "XDG_CONFIG_HOME",
    "PI_CODING_AGENT_DIR",
    "COPILOT_HOME",
    "SETMYVIBE_TEST_CRASH_AT",
    "SETMYVIBE_TEST_CHECKPOINT_LOG",
    "SETMYVIBE_TEST_SLEEP_AT",
    "SETMYVIBE_TEST_SLEEP_SECONDS",
)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if os.environ.get("SETMYVIBE_LIVE") == "1":
        return
    skip = pytest.mark.skip(reason="live tests need SETMYVIBE_LIVE=1")
    for item in items:
        if item.get_closest_marker("live") is not None:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    # On Windows the host folders come from these, not from the home folder.
    monkeypatch.setenv("APPDATA", str(home / "AppData" / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData" / "Local"))
    monkeypatch.setenv("SETMYVIBE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("SETMYVIBE_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("SETMYVIBE_DATA_DIR", str(tmp_path / "data"))
    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    monkeypatch.setenv("PATH", str(empty_bin) + os.pathsep + str(Path(sys.executable).parent))
    monkeypatch.setenv("SETMYVIBE_LOCK_TIMEOUT", "2")
    for name in _CLEARED:
        monkeypatch.delenv(name, raising=False)
    yield


class FakeCli:
    def __init__(self, log: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self._log = log
        self._monkeypatch = monkeypatch

    def calls(self) -> list[dict[str, object]]:
        if not self._log.exists():
            return []
        return [json.loads(line) for line in self._log.read_text(encoding="utf-8").splitlines() if line]

    def fail_on(self, text: str) -> None:
        self._monkeypatch.setenv("SETMYVIBE_FAKE_CLI_FAIL", text)

    def clear_failure(self) -> None:
        self._monkeypatch.delenv("SETMYVIBE_FAKE_CLI_FAIL", raising=False)


@pytest.fixture
def fake_cli(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeCli:
    from tests.fakes.home import install_fake_cli

    bin_dir = tmp_path / "bin"
    install_fake_cli(bin_dir, ("claude", "codex", "opencode", "pi", "cursor-agent", "code"), sys.executable)
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))
    log = tmp_path / "fakecli.log"
    monkeypatch.setenv("SETMYVIBE_FAKE_CLI_LOG", str(log))
    monkeypatch.delenv("SETMYVIBE_FAKE_CLI_FAIL", raising=False)
    return FakeCli(log, monkeypatch)
