from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from tests.integration.surfaces.cli import run_json, write_plan
from tests.integration.surfaces.helpers import home, make_codex_configurable, write_vibe

pytestmark = pytest.mark.needs_links

MODES = ("copy", "symlink")


def _source() -> Path:
    source = home() / "skills-src" / "sk"
    source.mkdir(parents=True)
    (source / "SKILL.md").write_text("---\nname: sk\ndescription: Test skill.\n---\n", encoding="utf-8")
    return source


def _vibe(mode: str) -> None:
    write_vibe(f'[[skill]]\nid = "sk"\nsource = "~/skills-src/sk"\ninstall_mode = "{mode}"\nhosts = ["codex"]\n')


def _installed_with_link(mode: str) -> tuple[Path, Path]:
    """Apply a skill, then link from inside the installed folder to a file outside; return the folder and the file."""
    make_codex_configurable()
    _source()
    _vibe(mode)
    payload = write_plan("apply")
    (change,) = payload["changes"]
    folder = Path(change["location"]["path"])
    outside = home() / "outside.txt"
    outside.write_text("keep me", encoding="utf-8")
    os.symlink(outside, folder / "python")
    return folder, outside


def _states(payload: dict[str, Any]) -> list[str]:
    return [row["state"] for row in payload["rows"]]


@pytest.mark.parametrize("mode", MODES)
def test_status_shows_a_link_in_an_installed_skill_as_drift(mode: str) -> None:
    _installed_with_link(mode)
    assert _states(run_json("status", "--owner", "user")) == ["drift"]


@pytest.mark.parametrize("mode", MODES)
def test_doctor_reports_a_link_in_an_installed_skill(mode: str) -> None:
    _installed_with_link(mode)
    assert run_json("doctor", "--owner", "user")["ok"] is False


@pytest.mark.parametrize("mode", MODES)
def test_plan_shows_a_link_in_an_installed_skill_as_conflict(mode: str) -> None:
    _installed_with_link(mode)
    (change,) = run_json("plan")["changes"]
    assert change["status"] == "conflict"


@pytest.mark.parametrize("mode", MODES)
def test_remove_takes_over_a_link_and_keeps_its_target(mode: str) -> None:
    folder, outside = _installed_with_link(mode)
    (change,) = run_json("remove", "--owner", "user")["changes"]
    assert change["status"] == "conflict"
    assert write_plan("remove", "--owner", "user", "--take-over", "skill:sk")["applied"] is True
    assert not folder.exists() and not folder.is_symlink()
    assert outside.read_text(encoding="utf-8") == "keep me"


@pytest.mark.parametrize("mode", MODES)
def test_apply_takes_over_a_link_and_keeps_its_target(mode: str) -> None:
    folder, outside = _installed_with_link(mode)
    write_plan("apply", "--take-over", "skill:sk")
    assert not (folder / "python").exists()
    assert outside.read_text(encoding="utf-8") == "keep me"
    assert _states(run_json("status", "--owner", "user")) == ["ok"]


def test_a_link_in_a_source_folder_stays_refused() -> None:
    make_codex_configurable()
    source = _source()
    os.symlink(home(), source / "loop", target_is_directory=True)
    _vibe("copy")
    (change,) = run_json("plan")["changes"]
    assert change["status"] == "blocked"
    assert "symbolic link inside a skill folder" in change["reason"]
