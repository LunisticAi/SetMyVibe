from __future__ import annotations

import json
import os
import stat

from setmyvibe.contracts import McpServer, Vibe
from setmyvibe.shared.engine.vibe_file import parse_vibe_file
from tests.integration.surfaces.cli import run, run_error, run_json, run_subprocess, write_plan
from tests.integration.surfaces.helpers import home, make_codex_configurable, vibe_path, write_vibe

CLAUDE_JSON = {
    "mcpServers": {
        "tok": {
            "type": "stdio",
            "command": "srv",
            "args": ["--x"],
            "env": {"TOKEN": "s3cr3t", "REF": "${REF}", "LOG_LEVEL": "info"},
        },
        "web": {"type": "http", "url": "https://x.invalid", "headers": {"Authorization": "Bearer abc"}},
    }
}


def _load() -> Vibe:
    return parse_vibe_file(
        vibe_path().read_text(encoding="utf-8"), base=vibe_path().parent, home=home(), read=lambda p: p.read_bytes()
    )


def test_mirror_from_claude_to_codex_writes_vibe_file() -> None:
    (home() / ".claude.json").write_text(json.dumps(CLAUDE_JSON))
    payload = run_json("mirror", "--from", "claude", "--to", "codex")
    text = vibe_path().read_text()
    assert "s3cr3t" not in text and "Bearer abc" not in text
    assert 'TOKEN = {env = "TOKEN"}' in text and 'LOG_LEVEL = "info"' in text
    assert sorted(payload["env_required"]) == ["REF", "TOKEN", "WEB_AUTHORIZATION"]
    assert len(_load().resources) == 2


def test_mirror_env_names() -> None:
    (home() / ".claude.json").write_text(json.dumps(CLAUDE_JSON))
    payload = run_json("mirror", "--from", "claude", "--to", "codex", "--env-names", '{"tok.TOKEN": "MY_TOKEN"}')
    assert "MY_TOKEN" in payload["env_required"] and "MY_TOKEN" in vibe_path().read_text()


def test_mirror_secrets_inline_writes_private_vibe_file() -> None:
    (home() / ".claude.json").write_text(json.dumps(CLAUDE_JSON))
    payload = run_json("mirror", "--from", "claude", "--to", "codex", "--secrets", "inline")
    text = vibe_path().read_text()
    assert "s3cr3t" in text and "Bearer abc" in text
    assert payload["env_required"] == ["REF"]
    if os.name == "posix":
        assert stat.S_IMODE(vibe_path().stat().st_mode) == 0o600
    assert len(_load().resources) == 2


def test_mirror_secrets_inline_makes_an_existing_vibe_file_private() -> None:
    (home() / ".claude.json").write_text(json.dumps(CLAUDE_JSON))
    write_vibe('[[mcp]]\nname = "other"\ncommand = "o"\n')
    if os.name == "posix":
        vibe_path().chmod(0o644)
    run_json("mirror", "--from", "claude", "--to", "codex", "--secrets", "inline")
    assert "s3cr3t" in vibe_path().read_text()
    if os.name == "posix":
        assert stat.S_IMODE(vibe_path().stat().st_mode) == 0o600


def test_mirror_skips_copy_skill_recorded_in_ledger() -> None:
    (home() / ".claude.json").write_text("{}")
    (home() / ".claude").mkdir()
    skill = vibe_path().parent / "sk"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: sk\ndescription: d\n---\nbody\n")
    write_vibe('[[skill]]\nid = "sk"\nsource = "./sk"\ninstall_mode = "copy"\nhosts = ["claude"]\n')
    write_plan("apply")
    assert (home() / ".claude" / "skills" / "sk" / "SKILL.md").exists()
    out = vibe_path().with_name("mirrored.toml")
    payload = run_json("mirror", "--from", "claude", "--to", "codex", "--include", "skills", "--write", str(out))
    assert "skill:sk (installed by SetMyVibe)" in payload["skipped"]


def test_mirror_merges_existing_file() -> None:
    (home() / ".claude.json").write_text(json.dumps(CLAUDE_JSON))
    write_vibe('[[mcp]]\nname = "tok"\ncommand = "mine"\n\n[[mcp]]\nname = "other"\ncommand = "o"\n')
    payload = run_json("mirror", "--from", "claude", "--to", "all", "--write", str(vibe_path()))
    names = {getattr(r, "name", None) for r in _load().resources}
    assert names == {"tok", "other", "web"}
    assert payload["updated"] == ["mcp:tok"]
    assert not any("already in the file" in item for item in payload["skipped"])


def test_mirror_repairs_an_existing_entry() -> None:
    (home() / ".claude.json").write_text(json.dumps(CLAUDE_JSON))
    write_vibe(
        '[[mcp]]\nname = "tok"\ncommand = "srv"\nargs = ["--x"]\n'
        'env = {LOG_LEVEL = {env = "LOG_LEVEL"}}\nhosts = ["antigravity"]\n'
    )
    payload = run_json("mirror", "--from", "claude", "--to", "codex", "--write", str(vibe_path()))
    assert payload["updated"] == ["mcp:tok"]
    assert payload["skipped"] == []
    tok = next(r for r in _load().resources if getattr(r, "name", None) == "tok")
    assert isinstance(tok, McpServer)
    assert tok.env["LOG_LEVEL"] == "info"
    assert tok.hosts == ("antigravity", "codex")
    payload = run_json("mirror", "--from", "claude", "--to", "codex", "--write", str(vibe_path()))
    assert payload["updated"] == []


def test_mirror_bad_arguments() -> None:
    assert run_error("mirror", "--from", "nope", "--to", "codex")["code"] == "invalid_input"
    assert run_error("mirror", "--from", "claude", "--to", "codex", "--include", "bogus")["code"] == "invalid_input"
    assert run_error("mirror", "--from", "claude", "--to", "codex", "--secrets", "bogus")["code"] == "invalid_input"
    assert run("mirror", "--to", "codex")[0] == 2


def test_sync_applies_to_new_host() -> None:
    make_codex_configurable()
    write_vibe('[[mcp]]\nname = "demo"\ncommand = "demo-server"\n')
    write_plan("apply")
    assert run_json("sync")["plans"] == []
    (home() / ".pi" / "agent").mkdir(parents=True)
    payload = write_plan("sync")
    assert payload["applied"] is True
    assert "demo" in (home() / ".pi" / "agent" / "mcp.json").read_text()
    assert run_json("sync")["plans"] == []


def test_sync_without_expect_previews() -> None:
    make_codex_configurable()
    write_vibe('[[mcp]]\nname = "demo"\ncommand = "demo-server"\n')
    write_plan("apply")
    (home() / ".pi" / "agent").mkdir(parents=True)
    payload = run_json("sync")
    assert payload["applied"] is False and len(payload["plans"]) == 1
    assert not (home() / ".pi" / "agent" / "mcp.json").exists()


def test_mirror_recovers_a_crashed_apply_first() -> None:
    make_codex_configurable()
    write_vibe()
    config = home() / ".codex" / "config.toml"
    digest = run_json("plan")["plan_digest"]
    crashed = run_subprocess("apply", "--expect", digest, env={"SETMYVIBE_TEST_CRASH_AT": "commit-0-after"})
    assert crashed.returncode == 97, crashed.stderr
    assert config.exists()
    target = str(vibe_path().with_name("mirrored.toml"))
    run_json("mirror", "--from", "codex", "--to", "claude", "--write", target)
    assert not config.exists()
