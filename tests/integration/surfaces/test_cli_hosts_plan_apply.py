from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from setmyvibe.domains.configuration.operations.state import StatePaths
from tests.conftest import FakeCli
from tests.fakes.services import current_env
from tests.integration.surfaces.cli import run_error, run_json, write_plan
from tests.integration.surfaces.helpers import home, make_codex_configurable, write_vibe

CHILD = """
import sys, time
from pathlib import Path
from setmyvibe.domains.configuration.operations.state import StatePaths
from setmyvibe.integrations.filesystem import FileLock
from tests.fakes.services import current_env
env = current_env()
with FileLock(StatePaths(env).host_lock_path(Path(sys.argv[2])), timeout=5):
    Path(sys.argv[1]).write_text("locked")
    time.sleep(3)
"""


def test_hosts_json_validates(fake_cli: FakeCli) -> None:
    payload = run_json("hosts")
    detections = payload["detections"]
    assert [d["host_id"] for d in detections][:2] == ["claude", "codex"]
    claude = detections[0]
    assert claude["installed"] is True and claude["version"] == "claude 0.0.0-fake"


def test_hosts_matrix(fake_cli: FakeCli) -> None:
    payload = run_json("hosts", "--matrix")
    assert "| claude |" in payload["matrix"] and "| codex |" in payload["matrix"]


def test_skill_folders_list_the_readers_of_each_folder() -> None:
    payload = run_json("skill_folders")
    folders = {entry["path"]: entry["host_ids"] for entry in payload["folders"]}
    assert folders[(home() / ".claude" / "skills").as_posix()] == ["claude", "opencode", "cursor", "devin"]
    assert not (home() / ".agents").exists()


def test_plan_without_vibe_file_is_invalid_input() -> None:
    detail = run_error("plan")
    assert detail["code"] == "invalid_input" and "No vibe file at" in detail["message"]


def test_plan_json_validates() -> None:
    make_codex_configurable()
    write_vibe()
    payload = run_json("plan")
    assert payload["summary"] == {
        "create": 2, "update": 0, "keep": 0, "remove": 0, "adopt": 0, "conflict": 0, "blocked": 0,
    }  # fmt: skip
    changes = payload["changes"]
    assert changes[0]["shell_command"] == "demo-server --flag"
    assert "TOKEN" in changes[0]["diff"] and not (home() / ".codex" / "config.toml").exists()


def test_apply_without_expect_previews() -> None:
    make_codex_configurable()
    write_vibe()
    payload = run_json("apply")
    assert payload["applied"] is False and payload["plan_digest"]
    assert not (home() / ".codex" / "config.toml").exists()


def test_apply_with_the_digest_writes_and_second_apply_changes_nothing() -> None:
    make_codex_configurable()
    write_vibe()
    payload = write_plan("apply")
    assert payload["applied"] is True and payload["log_path"]
    text = (home() / ".codex" / "config.toml").read_text()
    assert "[mcp_servers.demo]" in text and 'env_vars = ["TOKEN"]' in text
    assert (home() / ".codex" / "AGENTS.md").exists()
    second = write_plan("apply")
    assert second["applied"] is False and {c["status"] for c in second["changes"]} == {"keep"}


def test_apply_with_a_stale_digest_fails() -> None:
    make_codex_configurable()
    write_vibe()
    digest = run_json("plan")["plan_digest"]
    (home() / ".codex" / "config.toml").write_text("# foreign\n")
    assert run_error("apply", "--expect", digest)["code"] == "stale_plan"


def test_apply_conflict_fails_with_conflict() -> None:
    make_codex_configurable()
    write_vibe()
    config = home() / ".codex" / "config.toml"
    config.write_text('[mcp_servers.demo]\ncommand = "theirs"\n')
    payload = run_json("plan")
    assert payload["summary"]["conflict"] == 1
    assert run_error("apply", "--expect", payload["plan_digest"])["code"] == "conflict"
    assert "theirs" in config.read_text()


def test_take_over() -> None:
    make_codex_configurable()
    write_vibe()
    config = home() / ".codex" / "config.toml"
    config.write_text('[mcp_servers.demo]\ncommand = "theirs"\n')
    write_plan("apply", "--take-over", "mcp:demo")
    assert "demo-server" in config.read_text() and "theirs" not in config.read_text()


def test_scope_local_for_claude(fake_cli: FakeCli, tmp_path: Path) -> None:
    project = tmp_path / "work"
    project.mkdir()
    write_vibe('[[mcp]]\nname = "demo"\ncommand = "demo-server"\nhosts = ["claude"]\n')
    write_plan("apply", "--scope", "local", "--project", str(project), "--host", "claude")
    data = json.loads((home() / ".claude.json").read_text())
    assert data["projects"][project.resolve().as_posix()]["mcpServers"]["demo"]["command"] == "demo-server"
    assert run_error("plan", "--scope", "user", "--project", str(project))["code"] == "invalid_input"


def test_lock_timeout(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    make_codex_configurable()
    write_vibe()
    digest = run_json("plan")["plan_digest"]
    monkeypatch.setenv("SETMYVIBE_LOCK_TIMEOUT", "0.3")
    flag = tmp_path / "flag"
    child = subprocess.Popen([sys.executable, "-c", CHILD, str(flag), str(home() / ".codex")])
    try:
        deadline = time.monotonic() + 10
        while not flag.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert run_error("apply", "--expect", digest)["code"] == "lock_timeout"
    finally:
        child.wait(timeout=10)
    assert StatePaths(current_env()).root.exists()


def test_unknown_host_is_invalid_input() -> None:
    write_vibe()
    assert run_error("plan", "--host", "nope")["code"] == "invalid_input"
