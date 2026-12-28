"""The skill store end to end through the engine, and the skill folders of each scope."""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import pytest

from setmyvibe.contracts import USER, InstallMode, ResourceKind, Scope, ScopeKind, Skill, Vibe
from setmyvibe.domains.configuration.operations.ledger import Ledger
from setmyvibe.domains.configuration.operations.state import StatePaths
from setmyvibe.domains.configuration.operations.status import owner_status
from setmyvibe.integrations.filesystem import Filesystem
from setmyvibe.integrations.processes import Processes
from setmyvibe.shared.engine.hosts.base import Host, HostContext, UnsupportedHandler
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders, skill_folder_readers
from setmyvibe.shared.engine.hosts.registry import BUILTIN_HOSTS
from tests.fakes import api
from tests.fakes.host import FAKE
from tests.fakes.services import current_env, real_services

FILES = Filesystem()


@pytest.mark.needs_links
def test_skill_store_end_to_end(tmp_path: Path) -> None:
    env = current_env()
    source = tmp_path / "src" / "sk"
    source.mkdir(parents=True)
    (source / "SKILL.md").write_text("---\nname: sk\ndescription: Test skill.\n---\n")
    vibe = Vibe(owner="o", resources=(Skill(id="sk", source=source),))
    api.apply(api.plan(vibe, hosts=["claude"], env=env), env=env)
    link = env.home / ".claude" / "skills" / "sk"
    target = FILES.link_target(link)
    assert target is not None and target.is_relative_to(env.skill_store_dir())
    copy_vibe = Vibe(owner="o", resources=(Skill(id="sk", source=source, install_mode=InstallMode.COPY),))
    api.apply(api.plan(copy_vibe, hosts=["claude"], env=env), env=env)
    assert not link.is_symlink() and (link / "SKILL.md").is_file()
    assert not (env.skill_store_dir() / "o").exists()
    api.apply(api.plan(vibe, hosts=["claude"], env=env), env=env)
    target = FILES.link_target(link)
    assert target is not None and target.is_relative_to(env.skill_store_dir())
    shutil.rmtree(source)
    assert (link / "SKILL.md").is_file()
    rows = owner_status("o", Ledger.load(StatePaths(env)), services=real_services(env))
    assert {row.state for row in rows} == {"ok"}
    api.apply(api.remove("o", env=env), env=env)
    assert not link.is_symlink()
    assert not (env.skill_store_dir() / "o").exists()


def _readers(hosts: Sequence[Host] = BUILTIN_HOSTS, scope: Scope = USER) -> dict[Path, tuple[str, ...]]:
    env = current_env()
    return skill_folder_readers(hosts, scope=scope, env=env, probe=Processes(env))


def test_skill_folders_list_the_hosts_that_read_each_folder() -> None:
    home = current_env().home
    folders = _readers()
    assert folders[home / ".agents" / "skills"] == (
        "codex", "opencode", "pi", "cursor", "antigravity", "devin", "cline", "junie", "amp", "zed",
    )  # fmt: skip
    assert folders[home / ".claude" / "skills"] == ("claude", "opencode", "cursor", "devin")
    assert folders[home / ".copilot" / "skills"] == ("copilot", "devin")
    assert folders[home / ".gemini" / "config" / "skills"] == ("antigravity",)
    assert folders[home / ".kiro" / "skills"] == ("kiro", "devin")
    assert not (home / ".agents").exists()


def test_skill_folders_follow_the_hosts() -> None:
    def shared(ctx: HostContext) -> Path:
        return ctx.env.home / ".agents" / "skills"

    extra = replace(FAKE, id="extra", skills=SkillFolders(shared, lambda ctx: (shared(ctx),)))
    home = current_env().home
    assert _readers((*BUILTIN_HOSTS, extra))[home / ".agents" / "skills"][-1] == "extra"


def test_skill_folders_for_a_project(tmp_path: Path) -> None:
    project = Scope(kind=ScopeKind.PROJECT, project=tmp_path.resolve())
    assert _readers(scope=project)[tmp_path.resolve() / ".claude" / "skills"][0] == "claude"


def test_skill_folders_leave_out_hosts_without_skills() -> None:
    noskills = replace(FAKE, id="noskills", skills=UnsupportedHandler(ResourceKind.SKILL, "no skills"))
    assert all("noskills" not in ids for ids in _readers((*BUILTIN_HOSTS, noskills)).values())
