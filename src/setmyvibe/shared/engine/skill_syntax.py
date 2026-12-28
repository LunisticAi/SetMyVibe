"""How an agent spells the optional features of a skill.

A host package describes its skill syntax with these types and passes it to its skill handler. The default is the
agentskills.io standard.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import TypeAlias

from setmyvibe.contracts import InvalidInputError

AGENT_SKILLS_NAME_RE = re.compile(r"^(?=.{1,64}$)[a-z0-9]+(?:-[a-z0-9]+)*$")


class SkillFeature(StrEnum):  # declaration order is the display order
    MANUAL_ONLY = "manual-only"
    USER_HIDDEN = "user-hidden"
    FORK_CONTEXT = "fork-context"
    ARGUMENT_HINT = "argument-hint"
    PRE_APPROVED_TOOLS = "pre-approved-tools"
    FILE_SCOPE = "file-scope"
    ARGUMENTS = "arguments"
    SHELL_COMMANDS = "shell-commands"
    SKILL_DIR = "skill-dir"


class FeatureKind(StrEnum):
    FLAG = "flag"
    TEXT = "text"
    LIST = "list"
    BODY = "body"


class LossPolicy(StrEnum):
    WARN = "warn"
    BLOCK = "block"


@dataclass(frozen=True, slots=True)
class FeatureRule:
    kind: FeatureKind
    loss: LossPolicy
    pattern: re.Pattern[str] | None = None  # BODY features only


FEATURE_RULES: Mapping[SkillFeature, FeatureRule] = MappingProxyType(
    {
        SkillFeature.MANUAL_ONLY: FeatureRule(FeatureKind.FLAG, LossPolicy.BLOCK),
        SkillFeature.USER_HIDDEN: FeatureRule(FeatureKind.FLAG, LossPolicy.WARN),
        SkillFeature.FORK_CONTEXT: FeatureRule(FeatureKind.FLAG, LossPolicy.WARN),
        SkillFeature.ARGUMENT_HINT: FeatureRule(FeatureKind.TEXT, LossPolicy.WARN),
        SkillFeature.PRE_APPROVED_TOOLS: FeatureRule(FeatureKind.LIST, LossPolicy.WARN),
        SkillFeature.FILE_SCOPE: FeatureRule(FeatureKind.LIST, LossPolicy.WARN),
        SkillFeature.ARGUMENTS: FeatureRule(FeatureKind.BODY, LossPolicy.WARN, re.compile(r"\$ARGUMENTS\b")),
        SkillFeature.SHELL_COMMANDS: FeatureRule(
            FeatureKind.BODY, LossPolicy.WARN, re.compile(r"!`[^`\n]+`|^```!", re.MULTILINE)
        ),
        SkillFeature.SKILL_DIR: FeatureRule(FeatureKind.BODY, LossPolicy.WARN, re.compile(r"\$\{CLAUDE_SKILL_DIR\}")),
    }
)


@dataclass(frozen=True, slots=True)
class FrontmatterKey:
    key: str  # a top-level key of the SKILL.md frontmatter

    def __post_init__(self) -> None:
        if self.key in ("", "name", "description"):
            raise InvalidInputError(f"a skill feature cannot be spelled with the frontmatter key {self.key!r}")


@dataclass(frozen=True, slots=True)
class SidecarKey:
    path: str  # relative POSIX path of a YAML file in the skill folder
    selector: tuple[str, ...]  # key path inside that file

    def __post_init__(self) -> None:
        pure = PurePosixPath(self.path)
        if (
            pure.is_absolute()
            or ".." in pure.parts
            or pure.as_posix() != self.path
            or pure.suffix not in (".yaml", ".yml")
        ):
            raise InvalidInputError(f"invalid sidecar path: {self.path!r}")
        if not self.selector or not all(self.selector):
            raise InvalidInputError(f"invalid sidecar selector: {self.selector!r}")


FlagValue: TypeAlias = str | bool | tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Spelling:
    feature: SkillFeature
    at: FrontmatterKey | SidecarKey
    on: FlagValue | None = None  # FLAG features: the value that means "on"; other kinds: None

    def __post_init__(self) -> None:
        kind = FEATURE_RULES[self.feature].kind
        if kind is FeatureKind.BODY:
            raise InvalidInputError(f"{self.feature} is a body token; it has no spelling")
        if (kind is FeatureKind.FLAG) == (self.on is None):
            raise InvalidInputError(f"{self.feature}: only a flag feature has an 'on' value, and it needs one")


@dataclass(frozen=True, slots=True, kw_only=True)
class SkillSyntax:
    spellings: tuple[Spelling, ...] = ()
    body_tokens: frozenset[SkillFeature] = frozenset()
    name_pattern: re.Pattern[str] | None = AGENT_SKILLS_NAME_RE  # None: every skill id is accepted
    requires_description: bool = True
    description_max: int | None = 1024

    def __post_init__(self) -> None:
        spelled = [spelling.feature for spelling in self.spellings]
        if len(spelled) != len(set(spelled)):
            raise InvalidInputError(f"a feature has more than one spelling: {', '.join(spelled)}")
        for feature in self.body_tokens:
            if FEATURE_RULES[feature].kind is not FeatureKind.BODY:
                raise InvalidInputError(f"{feature} is not a body token")
        if self.description_max is not None and self.description_max <= 0:
            raise InvalidInputError(f"description_max must be positive: {self.description_max}")

    def spelling(self, feature: SkillFeature) -> Spelling | None:
        return next((s for s in self.spellings if s.feature is feature), None)

    def features(self) -> tuple[SkillFeature, ...]:
        have = self.body_tokens | {s.feature for s in self.spellings}
        return tuple(feature for feature in SkillFeature if feature in have)


STANDARD_SYNTAX = SkillSyntax()
DISABLE_MODEL_INVOCATION = Spelling(SkillFeature.MANUAL_ONLY, FrontmatterKey("disable-model-invocation"), True)
USER_INVOCABLE_FALSE = Spelling(SkillFeature.USER_HIDDEN, FrontmatterKey("user-invocable"), False)
CONTEXT_FORK = Spelling(SkillFeature.FORK_CONTEXT, FrontmatterKey("context"), "fork")
ARGUMENT_HINT = Spelling(SkillFeature.ARGUMENT_HINT, FrontmatterKey("argument-hint"))
ALLOWED_TOOLS = Spelling(SkillFeature.PRE_APPROVED_TOOLS, FrontmatterKey("allowed-tools"))
PATHS = Spelling(SkillFeature.FILE_SCOPE, FrontmatterKey("paths"))
