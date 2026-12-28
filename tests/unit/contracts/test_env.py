from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import Env


def _env(vars: dict[str, str], home: Path = Path("/home/u")) -> Env:
    return Env(os="linux", home=home, vars=vars, cwd=Path("/work"))


def test_overrides() -> None:
    env = _env({"SETMYVIBE_STATE_DIR": "/s", "SETMYVIBE_CONFIG_DIR": "/c"})
    assert env.state_dir() == Path("/s")
    assert env.config_dir() == Path("/c")


def test_empty_variable_counts_as_unset() -> None:
    env = _env({"X": ""})
    assert env.var("X") is None
    assert env.path_var("X") is None


def test_path_var_expands_home() -> None:
    assert _env({"X": "~/a"}).path_var("X") == Path("/home/u/a")
    assert _env({"X": "rel"}).path_var("X") == Path("/work/rel")


def test_local_appdata_default() -> None:
    assert _env({}).local_appdata() == Path("/home/u/AppData/Local")


def test_roaming_appdata_uses_appdata_then_default() -> None:
    assert _env({"APPDATA": "/r"}).roaming_appdata() == Path("/r")
    assert _env({}).roaming_appdata() == Path("/home/u/AppData/Roaming")


def test_data_dir_override() -> None:
    env = _env({"SETMYVIBE_DATA_DIR": "/d"})
    assert env.data_dir() == Path("/d")
    assert env.skill_store_dir() == Path("/d/skills")


def test_data_dir_default_uses_platformdirs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("setmyvibe.contracts.platformdirs.user_data_dir", lambda *_a, **_k: "/x")
    assert _env({}).data_dir() == Path("/x")


def test_skill_store_entry_is_keyed_by_destination() -> None:
    env = _env({"SETMYVIBE_DATA_DIR": "/d"})
    one = env.skill_store_entry("o", "sk", Path("/h/a/sk"))
    two = env.skill_store_entry("o", "sk", Path("/h/b/sk"))
    assert one != two
    assert one == env.skill_store_entry("o", "sk", Path("/h/a/sk"))
    assert one.parent == two.parent == Path("/d/skills/o/sk")
    assert len(one.name) == 16
    assert all(c in "0123456789abcdef" for c in one.name)
