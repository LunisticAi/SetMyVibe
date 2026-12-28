from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import holds_secrets


@pytest.mark.parametrize("name", [".claude.json", "settings.jsonc", "config.toml"])
def test_config_files_hold_secrets(name: str) -> None:
    assert holds_secrets(Path("/h") / name)


@pytest.mark.parametrize("name", ["CLAUDE.md", "hook.py", "SKILL"])
def test_other_files_do_not(name: str) -> None:
    assert not holds_secrets(Path("/h") / name)
