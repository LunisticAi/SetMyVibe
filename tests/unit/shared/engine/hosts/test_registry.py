from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from setmyvibe.contracts import InvalidInputError
from setmyvibe.shared.engine.hosts import registry
from setmyvibe.shared.engine.hosts.registry import all_hosts, detect_hosts, get_host, resolve_selection
from tests.fakes.ctx import make_env
from tests.fakes.host import FAKE, FAKE_CLI, FAKE_TOML
from tests.fakes.probe import FakeProbe


def test_builtin_order() -> None:
    assert [h.id for h in registry.BUILTIN_HOSTS] == [
        "claude",
        "codex",
        "opencode",
        "pi",
        "cursor",
        "copilot",
        "antigravity",
        "kiro",
        "devin",
        "cline",
        "junie",
        "amp",
        "zed",
    ]


class _Entry:
    def __init__(self, name: str, loaded: object) -> None:
        self.name = name
        self._loaded = loaded

    def load(self) -> object:
        return self._loaded


def _patch_entries(monkeypatch: pytest.MonkeyPatch, entries: list[_Entry]) -> None:
    def fake_entry_points(*, group: str) -> list[Any]:
        assert group == "setmyvibe.hosts"
        return entries

    monkeypatch.setattr(registry, "entry_points", fake_entry_points)


def test_entry_point_loading(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_entries(monkeypatch, [_Entry("fake", FAKE)])
    assert FAKE in all_hosts()


def test_duplicate_id_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_entries(monkeypatch, [_Entry("a", FAKE), _Entry("b", replace(FAKE))])
    with pytest.raises(InvalidInputError, match="Duplicate host id: fake"):
        all_hosts()


def test_non_host_entry_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_entries(monkeypatch, [_Entry("bad", 42)])
    with pytest.raises(InvalidInputError, match="bad"):
        all_hosts()


def test_selection_installed_all_and_list(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    (env.home / ".faketoml").mkdir()
    hosts = (FAKE, FAKE_TOML, FAKE_CLI)
    detections = {d.host_id: d for d in detect_hosts(hosts, env, FakeProbe(), versions=False)}
    assert [h.id for h in resolve_selection("installed", hosts, detections)] == ["faketoml"]
    assert [h.id for h in resolve_selection("all", hosts, detections)] == ["fake", "faketoml", "fakecli"]
    assert [h.id for h in resolve_selection(["fakecli", "fake"], hosts, detections)] == ["fake", "fakecli"]


def test_unknown_host_raises(tmp_path: Path) -> None:
    with pytest.raises(InvalidInputError, match="Unknown host 'nope'"):
        get_host((FAKE,), "nope")
    with pytest.raises(InvalidInputError):
        resolve_selection(["nope"], (FAKE,), {})
    with pytest.raises(InvalidInputError):
        resolve_selection("everything", (FAKE,), {})
