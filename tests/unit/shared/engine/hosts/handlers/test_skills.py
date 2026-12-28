from __future__ import annotations

from pathlib import Path

from setmyvibe.contracts import InstallMode, Operation, Skill, Strategy, TreeSpec
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders
from setmyvibe.shared.engine.skill_syntax import STANDARD_SYNTAX, SkillSyntax
from tests.fakes.ctx import make_ctx
from tests.fakes.host import FAKE


def test_destination_is_write_root_plus_id(tmp_path: Path) -> None:
    ctx = make_ctx(FAKE, tmp_path)
    (target,) = FAKE.skills.targets(Skill(id="s", source=tmp_path / "src"), ctx)
    assert target.location.strategy is Strategy.TREE
    assert target.location.path == tmp_path / "home" / ".shared-skills" / "s"
    assert target.operation is Operation.PLACE_TREE
    dest = tmp_path / "home" / ".shared-skills" / "s"
    store = ctx.env.skill_store_entry(ctx.owner, "s", dest)
    assert target.value == TreeSpec(source=tmp_path / "src", mode=InstallMode.SYMLINK, store=store)
    assert store.is_relative_to(ctx.env.skill_store_dir())


def test_target_uses_host_source_override(tmp_path: Path) -> None:
    ctx = make_ctx(FAKE, tmp_path)
    skill = Skill(
        id="s", source=tmp_path / "src", sources={"fake": tmp_path / "fake-src"}, install_mode=InstallMode.COPY
    )
    (target,) = FAKE.skills.targets(skill, ctx)
    assert target.value == TreeSpec(source=tmp_path / "fake-src", mode=InstallMode.COPY)


def test_reads_are_exposed(tmp_path: Path) -> None:
    ctx = make_ctx(FAKE, tmp_path)
    (target,) = FAKE.skills.targets(Skill(id="s", source=tmp_path / "src"), ctx)
    assert target.reads == (tmp_path / "home" / ".fake" / "skills", tmp_path / "home" / ".shared-skills")


def test_default_syntax_is_standard() -> None:
    assert SkillFolders(lambda ctx: ctx.root, lambda ctx: ()).syntax is STANDARD_SYNTAX


def test_syntax_is_exposed() -> None:
    syntax = SkillSyntax(requires_description=False)
    assert SkillFolders(lambda ctx: ctx.root, lambda ctx: (), syntax=syntax).syntax is syntax


def test_symlinks_are_allowed_by_default_and_can_be_refused() -> None:
    assert SkillFolders(lambda ctx: ctx.root, lambda ctx: ()).allows_symlinks is True
    assert SkillFolders(lambda ctx: ctx.root, lambda ctx: (), allows_symlinks=False).allows_symlinks is False
