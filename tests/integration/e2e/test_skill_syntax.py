"""Skill syntax conversion through the real CLI process.

Two skills, each in the syntax of another agent, are installed for every agent at
user scope: plan, apply, read the placed copies back, apply again, and remove. The
fake mode always runs. The live mode (SETMYVIBE_LIVE=1) also asks the real agents
which skills they loaded, before and after remove.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from setmyvibe.shared.engine.codecs.frontmatter import split_frontmatter
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders
from setmyvibe.shared.engine.hosts.registry import all_hosts
from setmyvibe.shared.engine.skill_syntax import SkillFeature
from tests.fakes.home import ALL_TOOLS, install_fake_cli
from tests.integration.e2e.agents import SKILL_READERS, SkillSeen, live_path
from tests.integration.e2e.sandbox import OWNER, Sandbox
from tests.integration.e2e.test_adapters import _system_path

SIDECAR = "agents/openai.yaml"
SKILLS: dict[str, dict[str, str]] = {
    # Codex syntax: manual-only is a key of the sidecar file.
    "smv-codex": {
        "SKILL.md": "---\nname: smv-codex\ndescription: Codex syntax, manual only.\n---\nCodex body.\n",
        SIDECAR: "interface:\n  display_name: Smv Codex\npolicy:\n  allow_implicit_invocation: false\n",
    },
    # Claude Code syntax: keys that most agents cannot express, and a body token.
    "smv-claude": {
        "SKILL.md": (
            "---\nname: smv-claude\ndescription: Claude syntax.\nargument-hint: '[file]'\n"
            "allowed-tools: Read\ncontext: fork\n---\nUse $ARGUMENTS.\n"
        ),
    },
}
BODIES = {"smv-codex": b"Codex body.\n", "smv-claude": b"Use $ARGUMENTS.\n"}


def _write_skills(box: Sandbox) -> dict[str, bytes]:
    lines = [f'owner = "{OWNER}"']
    sources: dict[str, bytes] = {}
    for name, files in SKILLS.items():
        folder = box.vibe_dir / "skills" / name
        for rel, text in files.items():
            (folder / rel).parent.mkdir(parents=True, exist_ok=True)
            (folder / rel).write_text(text, encoding="utf-8", newline="\n")
            sources[f"{name}/{rel}"] = (folder / rel).read_bytes()
        lines += ["", "[[skill]]", f'id = "{name}"', f"source = {json.dumps(str(folder))}"]
    box.vibe_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return sources


def _source_bytes(box: Sandbox) -> dict[str, bytes]:
    root = box.vibe_dir / "skills"
    files = (p for p in sorted(root.rglob("*")) if p.is_file() and p.relative_to(root).parts[0] in SKILLS)
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in files}


def _fields(folder: Path, name: str) -> dict[str, Any]:
    split = split_frontmatter((folder / name / "SKILL.md").read_bytes())
    assert split.body == BODIES[name], split.body
    return dict(split.fields or {})


def _without_manual_only(host_ids: list[str]) -> list[str]:
    syntax = {h.id: h.skills.syntax for h in all_hosts() if isinstance(h.skills, SkillFolders)}
    return [h for h in host_ids if SkillFeature.MANUAL_ONLY not in syntax[h].features()]


def _skill_changes(box: Sandbox, *args: str) -> dict[tuple[str, Path], dict[str, Any]]:
    changes = box.json(*args)["changes"]
    return {(c["resource_id"], Path(c["location"]["path"])): c for c in changes if c["kind"] == "skill"}


def run_skill_series(box: Sandbox, live: bool) -> None:
    sources = _write_skills(box)
    select = ["--vibe-file", str(box.vibe_path), "--scope", "user"]
    claude, shared = box.home / ".claude" / "skills", box.home / ".agents" / "skills"
    detected = {d["host_id"] for d in box.json("hosts")["detections"] if d["installed"]}

    # 1. The plan creates each skill, or blocks it where a configurable reader cannot express manual-only.
    plan = _skill_changes(box, "plan", *select)
    assert {c["status"] for c in plan.values()} <= {"create", "blocked"}, plan
    in_claude = plan[("skill:smv-codex", claude / "smv-codex")]
    assert in_claude["status"] == "create" and {"claude", "devin"} <= set(in_claude["host_ids"]), in_claude
    in_shared = plan[("skill:smv-codex", shared / "smv-codex")]
    blockers = [h for h in _without_manual_only(in_shared["host_ids"]) if h in detected]
    if blockers:
        assert in_shared["status"] == "blocked", in_shared
        assert in_shared["reason"] == f"manual-only is not available in {', '.join(blockers)}", in_shared
    else:
        assert in_shared["status"] == "create", in_shared
        assert any(n.endswith("(not detected)") for n in in_shared["notes"]), in_shared
    hint = plan[("skill:smv-claude", shared / "smv-claude")]
    assert hint["status"] == "create" and any("is lost for" in n for n in hint["notes"]), hint

    # 2. Apply places converted copies; the bodies and the source folders do not change.
    assert box.write("apply", *select)["applied"] is True
    codex_for_claude = _fields(claude, "smv-codex")
    assert codex_for_claude["disable-model-invocation"] is True and codex_for_claude["triggers"] == ["user"]
    assert yaml.safe_load((claude / "smv-codex" / SIDECAR).read_text(encoding="utf-8")) == {
        "interface": {"display_name": "Smv Codex"}
    }
    claude_for_claude = _fields(claude, "smv-claude")
    assert claude_for_claude["context"] == "fork" and claude_for_claude["subagent"] is True
    claude_for_shared = _fields(shared, "smv-claude")
    assert "context" not in claude_for_shared and claude_for_shared["subagent"] is True
    assert claude_for_shared["argument-hint"] == "[file]" and claude_for_shared["allowed-tools"] == "Read"
    if not blockers:
        sidecar = yaml.safe_load((shared / "smv-codex" / SIDECAR).read_text(encoding="utf-8"))
        assert sidecar["policy"] == {"allow_implicit_invocation": False}
        assert _fields(shared, "smv-codex")["triggers"] == ["user"]
    assert _source_bytes(box) == sources
    rows = box.json("status", "--owner", OWNER)["rows"]
    assert rows and {r["state"] for r in rows} == {"ok"}, rows

    # 3. A second apply changes nothing.
    again = _skill_changes(box, "plan", *select)
    assert {c["status"] for c in again.values()} <= {"keep", "blocked"}, again
    assert box.write("apply", *select)["applied"] is False

    # 4. The real agents load the converted copies.
    if live:
        _check_agents(box, claude, present=True)

    # 5. Remove deletes every placed copy and keeps the sources.
    box.write("remove", "--owner", OWNER, "--scope", "user")
    placed = [p for p in box.home.rglob("smv-*") if p.parent.name == "skills"]
    assert placed == [], placed
    assert _source_bytes(box) == sources
    if live:
        _check_agents(box, claude, present=False)


def _check_agents(box: Sandbox, claude: Path, present: bool) -> None:
    for reader in SKILL_READERS.values():
        if shutil.which(reader.executable, path=box.path) is None:
            continue
        seen = [s for s in reader.read(box) if s.name in SKILLS]
        if not present:
            assert seen == [], (reader.host_id, seen)
            continue
        assert {s.name for s in seen} == set(SKILLS), (reader.host_id, seen)
        if reader.host_id == "opencode":
            assert SkillSeen("smv-codex", claude.as_posix()) in seen, seen
        if reader.host_id == "devin":
            # Devin lists the copy of each folder that it reads.
            assert {s.detail for s in seen if s.name == "smv-codex"} == {"user"}, seen
            assert {s.detail for s in seen if s.name == "smv-claude"} == {"user, model"}, seen


def test_skill_conversion_with_fake_clis(tmp_path: Path) -> None:
    bin_dir = tmp_path / "fake-bin"
    install_fake_cli(bin_dir, ALL_TOOLS, sys.executable)
    box = Sandbox(tmp_path / "box", os.pathsep.join([str(bin_dir), *_system_path()]))
    run_skill_series(box, live=False)


@pytest.mark.live
def test_skill_conversion_with_real_agents(tmp_path: Path) -> None:
    run_skill_series(Sandbox(tmp_path / "box", live_path()), live=True)
