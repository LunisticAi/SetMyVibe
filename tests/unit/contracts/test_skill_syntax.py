from __future__ import annotations

import pytest

from setmyvibe.contracts import InvalidInputError
from setmyvibe.shared.engine.skill_syntax import (
    AGENT_SKILLS_NAME_RE,
    ARGUMENT_HINT,
    DISABLE_MODEL_INVOCATION,
    FEATURE_RULES,
    PATHS,
    STANDARD_SYNTAX,
    FrontmatterKey,
    SidecarKey,
    SkillFeature,
    SkillSyntax,
    Spelling,
)


@pytest.mark.parametrize("key", ["", "name", "description"])
def test_frontmatter_key_refused(key: str) -> None:
    with pytest.raises(InvalidInputError):
        FrontmatterKey(key)


@pytest.mark.parametrize("path", ["", "/a.yaml", "../a.yaml", "a/./b.yaml", "SKILL.md", "a.json"])
def test_sidecar_path_refused(path: str) -> None:
    with pytest.raises(InvalidInputError):
        SidecarKey(path, ("k",))


@pytest.mark.parametrize("selector", [(), ("",), ("a", "")])
def test_sidecar_selector_refused(selector: tuple[str, ...]) -> None:
    with pytest.raises(InvalidInputError):
        SidecarKey("a.yaml", selector)


def test_body_feature_cannot_be_spelled() -> None:
    with pytest.raises(InvalidInputError):
        Spelling(SkillFeature.ARGUMENTS, FrontmatterKey("x"))


def test_flag_needs_an_on_value() -> None:
    with pytest.raises(InvalidInputError):
        Spelling(SkillFeature.MANUAL_ONLY, FrontmatterKey("x"))


@pytest.mark.parametrize("feature", [SkillFeature.ARGUMENT_HINT, SkillFeature.FILE_SCOPE])
def test_text_and_list_have_no_on_value(feature: SkillFeature) -> None:
    with pytest.raises(InvalidInputError):
        Spelling(feature, FrontmatterKey("x"), True)


def test_one_spelling_per_feature() -> None:
    with pytest.raises(InvalidInputError):
        SkillSyntax(spellings=(DISABLE_MODEL_INVOCATION, DISABLE_MODEL_INVOCATION))


def test_body_tokens_are_body_features() -> None:
    with pytest.raises(InvalidInputError):
        SkillSyntax(body_tokens=frozenset({SkillFeature.MANUAL_ONLY}))


@pytest.mark.parametrize("limit", [0, -1])
def test_description_max_is_positive(limit: int) -> None:
    with pytest.raises(InvalidInputError):
        SkillSyntax(description_max=limit)


def test_feature_rules_cover_every_feature() -> None:
    assert list(FEATURE_RULES) == list(SkillFeature)


@pytest.mark.parametrize(
    ("feature", "text", "matches"),
    [
        (SkillFeature.SHELL_COMMANDS, "Run !`git status`", True),
        (SkillFeature.SHELL_COMMANDS, "x\n```!\nls\n```", True),
        (SkillFeature.SHELL_COMMANDS, "Run `git status`!", False),
        (SkillFeature.ARGUMENTS, "Use $ARGUMENTS", True),
        (SkillFeature.ARGUMENTS, "$ARGUMENTSX", False),
        (SkillFeature.SKILL_DIR, "${CLAUDE_SKILL_DIR}/x", True),
        (SkillFeature.SKILL_DIR, "$CLAUDE_SKILL_DIR", False),
    ],
)
def test_body_patterns(feature: SkillFeature, text: str, matches: bool) -> None:
    pattern = FEATURE_RULES[feature].pattern
    assert pattern is not None
    assert bool(pattern.search(text)) is matches


def test_agent_skills_name_re() -> None:
    assert AGENT_SKILLS_NAME_RE.match("pdf-tools")
    for name in ("Pdf", "a--b", "-a", "a-", "a" * 65, ""):
        assert not AGENT_SKILLS_NAME_RE.match(name), name


def test_features_are_in_catalog_order() -> None:
    syntax = SkillSyntax(
        spellings=(PATHS, ARGUMENT_HINT, DISABLE_MODEL_INVOCATION),
        body_tokens=frozenset({SkillFeature.ARGUMENTS}),
    )
    assert syntax.features() == (
        SkillFeature.MANUAL_ONLY,
        SkillFeature.ARGUMENT_HINT,
        SkillFeature.FILE_SCOPE,
        SkillFeature.ARGUMENTS,
    )
    assert syntax.spelling(SkillFeature.FILE_SCOPE) == PATHS
    assert syntax.spelling(SkillFeature.USER_HIDDEN) is None


def test_standard_syntax_values() -> None:
    assert STANDARD_SYNTAX.features() == ()
    assert STANDARD_SYNTAX.name_pattern is AGENT_SKILLS_NAME_RE
    assert STANDARD_SYNTAX.requires_description is True
    assert STANDARD_SYNTAX.description_max == 1024
