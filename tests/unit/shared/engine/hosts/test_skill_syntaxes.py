from __future__ import annotations

import pytest

from setmyvibe.contracts import ResourceKind
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders
from setmyvibe.shared.engine.hosts.registry import BUILTIN_HOSTS
from setmyvibe.shared.engine.skill_syntax import FrontmatterKey, SidecarKey, SkillFeature, SkillSyntax

ALL = [feature.value for feature in SkillFeature]

FEATURES = {
    "claude": ALL,
    "codex": ["manual-only"],
    "opencode": ["manual-only"],
    "pi": ["manual-only"],
    "cursor": ["manual-only", "file-scope"],
    "copilot": ["manual-only", "user-hidden", "fork-context", "argument-hint"],
    "antigravity": [],
    "kiro": ["arguments"],
    "devin": ["manual-only", "user-hidden", "fork-context", "argument-hint", "pre-approved-tools"],
    "cline": [],
    "junie": [],
    "amp": [],
    "zed": ["manual-only"],
}

# host: (has a name pattern, requires a description, description limit)
RULES: dict[str, tuple[bool, bool, int | None]] = {
    "claude": (False, False, 1536),
    "codex": (True, True, 1024),
    "opencode": (False, True, None),
    "pi": (True, True, 1024),
    "cursor": (True, True, 1024),
    "copilot": (True, True, 1024),
    "antigravity": (False, True, None),
    "kiro": (True, True, 1024),
    "devin": (True, False, 1024),
    "cline": (False, True, 1024),
    "junie": (False, False, 1024),
    "amp": (True, True, 1024),
    "zed": (True, True, 1024),
}


def _syntaxes() -> dict[str, SkillSyntax]:
    result: dict[str, SkillSyntax] = {}
    for host in BUILTIN_HOSTS:
        handler = host.handler(ResourceKind.SKILL)
        assert isinstance(handler, SkillFolders)
        result[host.id] = handler.syntax
    return result


def test_every_builtin_host_describes_its_skills() -> None:
    assert sorted(_syntaxes()) == sorted(FEATURES) == sorted(RULES)


@pytest.mark.parametrize(("host_id", "features"), FEATURES.items())
def test_host_features(host_id: str, features: list[str]) -> None:
    assert [feature.value for feature in _syntaxes()[host_id].features()] == features


@pytest.mark.parametrize(("host_id", "rules"), RULES.items())
def test_host_rules(host_id: str, rules: tuple[bool, bool, int | None]) -> None:
    syntax = _syntaxes()[host_id]
    assert (syntax.name_pattern is not None, syntax.requires_description, syntax.description_max) == rules


def test_one_place_means_one_feature() -> None:
    meanings: dict[tuple[FrontmatterKey | SidecarKey, object], set[SkillFeature]] = {}
    for syntax in _syntaxes().values():
        for spelling in syntax.spellings:
            meanings.setdefault((spelling.at, spelling.on), set()).add(spelling.feature)
    assert all(len(features) == 1 for features in meanings.values())
