from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from tests.integration.surfaces.cli import run_error, run_json, write_plan
from tests.integration.surfaces.helpers import home, make_codex_configurable, write_vibe


def _state_file(name: str) -> Path:
    return Path(os.environ["SETMYVIBE_STATE_DIR"]) / name


def _applied_ledger() -> tuple[Path, dict[str, Any]]:
    make_codex_configurable()
    write_vibe()
    write_plan("apply")
    path = _state_file("ledger.json")
    return path, json.loads(path.read_text(encoding="utf-8"))


_DAMAGE = {
    "vibes-list": lambda data: {**data, "vibes": []},
    "records-mapping": lambda data: {**data, "records": {}},
    "hints-string": lambda data: {**data, "records": [{**data["records"][0], "hints": "x"}]},
    "strategy": lambda data: {**data, "records": [{**data["records"][0], "strategy": "bogus"}]},
    "operation": lambda data: {**data, "records": [{**data["records"][0], "operation": "bogus"}]},
    "host-ids-string": lambda data: {**data, "records": [{**data["records"][0], "host_ids": "codex"}]},
    "selector-number": lambda data: {**data, "records": [{**data["records"][0], "selector": 3}]},
    "vibe-host-ids": lambda data: {**data, "vibes": {"user": {**data["vibes"]["user"], "host_ids": 1}}},
}
_COMMANDS = (("status", "--owner", "user"), ("doctor",), ("plan",), ("remove", "--owner", "user"))


@pytest.mark.parametrize("damage", _DAMAGE.values(), ids=_DAMAGE.keys())
def test_a_damaged_ledger_is_an_input_error_that_names_it(damage: Any) -> None:
    path, data = _applied_ledger()
    path.write_text(json.dumps(damage(data)), encoding="utf-8")
    before = path.read_bytes()
    for command in _COMMANDS:
        detail = run_error(*command)
        assert detail["code"] == "invalid_input" and str(path) in detail["message"], (command, detail)
    assert path.read_bytes() == before


@pytest.mark.parametrize("raw", [b"[" * 100000, b"\xff\xfe"], ids=["nested", "not-utf-8"])
def test_an_unreadable_ledger_is_an_input_error(raw: bytes) -> None:
    path, _ = _applied_ledger()
    path.write_bytes(raw)
    detail = run_error("status", "--owner", "user")
    assert detail["code"] == "invalid_input" and str(path) in detail["message"]
    assert path.read_bytes() == raw


def _folder(path: Path) -> str:
    path.mkdir(parents=True, exist_ok=True)
    return str(path)


def _fails_on(path: Path | str, *command: str) -> None:
    detail = run_error(*command)
    assert detail["code"] == "invalid_input" and str(path) in detail["message"], detail


def test_a_vibe_file_that_is_a_folder() -> None:
    folder = _folder(home() / "folder")
    _fails_on(folder, "plan", "--vibe-file", folder)


def test_mirror_writes_to_a_folder() -> None:
    make_codex_configurable()
    folder = _folder(home() / "folder")
    _fails_on(folder, "mirror", "--from", "codex", "--to", "claude", "--write", folder)


def test_a_content_file_that_is_a_folder() -> None:
    make_codex_configurable()
    write_vibe('[[instructions]]\nid = "policy"\ncontent_file = "."\nhosts = ["codex"]\n')
    _fails_on(os.environ["SETMYVIBE_CONFIG_DIR"], "plan")


def test_an_agent_file_that_is_a_folder() -> None:
    make_codex_configurable()
    write_vibe()
    path = home() / ".codex" / "AGENTS.md"
    _folder(path)
    _fails_on(path, "plan", "--host", "codex")


def test_a_vibe_file_that_is_not_utf8() -> None:
    make_codex_configurable()
    vibe = write_vibe()
    vibe.write_bytes(b"\xff\xfe")
    _fails_on(vibe, "plan")
    _fails_on(vibe, "mirror", "--from", "codex", "--to", "claude")


def test_a_content_file_that_is_not_utf8() -> None:
    make_codex_configurable()
    content = home() / "policy.md"
    content.write_bytes(b"\xff\xfe")
    write_vibe(f'[[instructions]]\nid = "policy"\ncontent_file = "{content.as_posix()}"\nhosts = ["codex"]\n')
    _fails_on(content, "plan")


def test_mirror_reads_instructions_that_are_not_utf8() -> None:
    make_codex_configurable()
    path = home() / ".codex" / "AGENTS.md"
    path.write_bytes(b"\xff\xfe")
    _fails_on(path, "mirror", "--from", "codex", "--to", "claude", "--include", "instructions")


@pytest.mark.needs_links
def test_mirror_reports_the_skills_that_it_leaves_out() -> None:
    skills = home() / ".claude" / "skills"
    linked = skills / "linked"
    linked.mkdir(parents=True)
    (linked / "SKILL.md").write_text("---\nname: linked\ndescription: Test skill.\n---\n", encoding="utf-8")
    os.symlink(home(), linked / "inner", target_is_directory=True)
    os.symlink(home() / "gone", skills / "dangling", target_is_directory=True)
    payload = run_json("mirror", "--from", "claude", "--to", "codex", "--include", "skills")
    skipped = payload["skipped"]
    assert any(entry.startswith("skill:dangling (") for entry in skipped), payload
    assert any(entry.startswith("skill:linked (") and "symbolic link" in entry for entry in skipped), payload
    assert "linked" not in Path(payload["vibe_file"]).read_text(encoding="utf-8")
