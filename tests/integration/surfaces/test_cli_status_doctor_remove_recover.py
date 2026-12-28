from __future__ import annotations

import os
from pathlib import Path

from tests.integration.surfaces.cli import run, run_error, run_json, run_subprocess, write_plan
from tests.integration.surfaces.helpers import home, make_codex_configurable, write_vibe


def _applied() -> None:
    make_codex_configurable()
    write_vibe()
    write_plan("apply")


def test_status_rows() -> None:
    _applied()
    payload = run_json("status", "--owner", "user")
    rows = payload["rows"]
    assert {r["resource_id"] for r in rows} == {"mcp:demo", "instructions:policy"}
    assert {r["state"] for r in rows} == {"ok"}
    (home() / ".codex" / "config.toml").write_text("model = 'x'\n")
    again = run_json("status", "--owner", "user")
    assert "missing" in {r["state"] for r in again["rows"]}


def test_doctor_failure_is_in_the_payload() -> None:
    _applied()
    assert run_json("doctor", "--owner", "user")["checks"]
    (home() / ".codex" / "config.toml").write_text("this = = broken")
    payload = run_json("doctor", "--owner", "user")
    assert payload["ok"] is False
    assert any(check["ok"] is False for check in payload["checks"])


def test_remove_restores_bytes() -> None:
    make_codex_configurable()
    config = home() / ".codex" / "config.toml"
    config.write_text('# mine\nmodel = "gpt-5"\n')
    before = config.read_bytes()
    write_vibe()
    write_plan("apply")
    assert config.read_bytes() != before
    payload = write_plan("remove", "--owner", "user")
    assert payload["applied"] is True
    assert config.read_bytes() == before
    assert not (home() / ".codex" / "AGENTS.md").exists()
    again = run_json("remove", "--owner", "user")
    assert again["applied"] is False and again["changes"] == []


def test_remove_without_expect_previews() -> None:
    _applied()
    payload = run_json("remove", "--owner", "user")
    assert payload["applied"] is False and payload["changes"]
    assert (home() / ".codex" / "config.toml").exists()


def test_recover_after_crash() -> None:
    make_codex_configurable()
    write_vibe()
    config = home() / ".codex" / "config.toml"
    digest = run_json("plan")["plan_digest"]
    crashed = run_subprocess("apply", "--expect", digest, env={"SETMYVIBE_TEST_CRASH_AT": "commit-0-after"})
    assert crashed.returncode == 97, crashed.stderr
    assert config.exists()
    payload = run_json("recover")
    assert [r["action"] for r in payload["recovered"]] == ["rolled-back"]
    assert not config.exists()
    assert run_json("recover")["recovered"] == []


def test_recover_blocked_is_journal_pending() -> None:
    make_codex_configurable()
    write_vibe()
    config = home() / ".codex" / "config.toml"
    digest = run_json("plan")["plan_digest"]
    crashed = run_subprocess("apply", "--expect", digest, env={"SETMYVIBE_TEST_CRASH_AT": "commit-0-after"})
    assert crashed.returncode == 97
    config.write_text("foreign = true\n")
    assert run_error("recover")["code"] == "journal_pending"


def test_every_json_output_validates() -> None:
    _applied()
    for args in (("hosts",), ("plan",), ("status", "--owner", "user"), ("doctor",), ("recover",)):
        run_json(*args)
    assert run("plan")[0] == 0
    assert os.environ["HOME"] and Path(os.environ["HOME"]).exists()
