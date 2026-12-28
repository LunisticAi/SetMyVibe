from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

from setmyvibe.contracts import ResourceKind
from setmyvibe.shared.engine.hosts.base import UnsupportedHandler
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders
from setmyvibe.shared.engine.hosts.matrix import render_host_matrix
from setmyvibe.shared.engine.hosts.registry import BUILTIN_HOSTS
from tests.fakes.host import FAKE

DOC = Path(__file__).resolve().parents[2] / "docs" / "reference" / "host-matrix.md"


def _table(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if line.startswith("|")) + "\n"


def test_docs_matrix_is_current() -> None:
    assert _table(DOC.read_text(encoding="utf-8")) == _table(render_host_matrix(BUILTIN_HOSTS))


def test_matrix_has_one_row_per_host() -> None:
    rows = [line for line in render_host_matrix(BUILTIN_HOSTS).splitlines() if line.startswith("| ")]
    assert [row.split("|")[1].strip() for row in rows[2:]] == [h.id for h in BUILTIN_HOSTS]


def test_matrix_reports_blocked_reasons() -> None:
    text = render_host_matrix(BUILTIN_HOSTS)
    assert "no: Cursor user rules live in the Cursor settings, not in a file" in text
    assert "CLAUDE_CONFIG_DIR" in text


def test_matrix_shows_the_skill_folders_of_each_host() -> None:
    rows = {row.split("|")[1].strip(): row for row in render_host_matrix(BUILTIN_HOSTS).splitlines()[2:]}
    assert "| ~/.agents/skills; also reads ~/.config/opencode/skills, ~/.claude/skills |" in rows["opencode"]
    assert "| ~/.agents/skills |" in rows["zed"]


def test_matrix_shows_a_skill_folder_outside_the_home_folder() -> None:
    outside = Path(os.path.abspath("/opt/agent/skills"))
    host = replace(FAKE, id="outside", skills=SkillFolders(lambda ctx: outside, lambda ctx: (outside,)))
    assert f"| {outside.as_posix()} |" in render_host_matrix([host])


def test_matrix_shows_no_skill_folder_for_a_host_without_skills() -> None:
    host = replace(FAKE, id="noskills", skills=UnsupportedHandler(ResourceKind.SKILL, "no skills"))
    row = render_host_matrix([host]).splitlines()[2]
    assert row.split("|")[5].strip() == "no"


def test_matrix_shows_the_skill_features_of_each_host() -> None:
    rows = {row.split("|")[1].strip(): row for row in render_host_matrix(BUILTIN_HOSTS).splitlines()[2:]}
    features = (
        "manual-only, user-hidden, fork-context, argument-hint, pre-approved-tools, file-scope, "
        "arguments, shell-commands, skill-dir"
    )
    assert f"| {features} |" in rows["claude"]
    assert "| standard |" in rows["amp"]


def test_matrix_shows_no_skill_features_for_a_host_without_skills() -> None:
    host = replace(FAKE, id="noskills", skills=UnsupportedHandler(ResourceKind.SKILL, "no skills"))
    row = render_host_matrix([host]).splitlines()[2]
    assert row.split("|")[6].strip() == "no"
