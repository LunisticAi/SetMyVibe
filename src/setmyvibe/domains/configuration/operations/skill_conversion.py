"""Convert one skill folder to the syntax of the agents that read its destination. Reads the source; never writes."""

from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import yaml

from setmyvibe.contracts import CodecError, JsonValue, Overrides
from setmyvibe.shared.engine.codecs.frontmatter import render_frontmatter, split_frontmatter
from setmyvibe.shared.engine.skill_syntax import (
    FEATURE_RULES,
    FeatureKind,
    FrontmatterKey,
    LossPolicy,
    SidecarKey,
    SkillFeature,
    SkillSyntax,
    Spelling,
)


@dataclass(frozen=True, slots=True)
class Reader:
    host_id: str
    syntax: SkillSyntax
    configurable: bool


@dataclass(frozen=True, slots=True)
class SkillConversion:
    overrides: Overrides = ()
    notes: tuple[str, ...] = ()
    blocked: str | None = None


@dataclass(frozen=True, slots=True)
class _Placement:
    feature: SkillFeature
    value: JsonValue
    host_id: str


_Place = FrontmatterKey | SidecarKey


class _Absent:
    pass


_ABSENT = _Absent()


def split_list(text: str) -> list[str]:
    """Split on commas and white space outside parentheses: "Read, Bash(git *)" -> ["Read", "Bash(git *)"]."""
    items: list[str] = []
    current = ""
    depth = 0
    for char in text:
        if depth == 0 and (char == "," or char.isspace()):
            if current:
                items.append(current)
            current = ""
            continue
        depth += 1 if char == "(" else -1 if char == ")" and depth else 0
        current += char
    if current:
        items.append(current)
    return items


def _where(at: _Place) -> str:
    return at.key if isinstance(at, FrontmatterKey) else f"{at.path}:{'.'.join(at.selector)}"


def _list_value(value: object) -> list[str] | None:
    if isinstance(value, str):
        return split_list(value)
    if isinstance(value, list):
        items = cast(list[object], value)
        if all(isinstance(item, str) for item in items):
            return cast(list[str], items)
    return None


def _same(feature: SkillFeature, value: object, other: object) -> bool:
    """Whether two spelled values mean the same for the feature."""
    kind = FEATURE_RULES[feature].kind
    if kind is FeatureKind.LIST:
        return _list_value(value) == _list_value(other)
    left = tuple(cast(list[object], value)) if isinstance(value, list) else value
    right = tuple(cast(list[object], other)) if isinstance(other, list) else other
    return type(left) is type(right) and left == right


def _lookup(data: object, selector: Sequence[str]) -> object:
    for key in selector:
        if not isinstance(data, dict) or key not in data:
            return _ABSENT
        data = cast(dict[str, object], data)[key]
    return data


def _delete(data: dict[str, object], selector: Sequence[str]) -> None:
    """Delete one key and every mapping that this leaves empty."""
    head, *rest = selector
    if not rest:
        data.pop(head, None)
        return
    child = data.get(head)
    if isinstance(child, dict):
        mapping = cast(dict[str, object], child)
        _delete(mapping, rest)
        if not mapping:
            del data[head]


def _assign(data: dict[str, object], selector: Sequence[str], value: object) -> None:
    for key in selector[:-1]:
        child = data.get(key)
        if not isinstance(child, dict):
            child = data[key] = {}
        data = cast(dict[str, object], child)
    data[selector[-1]] = value


def _load_sidecars(source: Path, spellings: Sequence[Spelling]) -> dict[str, dict[str, object] | None] | str:
    """Each sidecar file that a description names (None when the skill has none), or why one does not parse."""
    loaded: dict[str, dict[str, object] | None] = {}
    for path in sorted({s.at.path for s in spellings if isinstance(s.at, SidecarKey)}):
        file = source / path
        if not file.is_file():
            loaded[path] = None
            continue
        try:
            data = yaml.safe_load(file.read_text(encoding="utf-8"))
        except (yaml.YAMLError, UnicodeDecodeError) as exc:
            return f"{file} does not parse: {exc}"
        if data is not None and not isinstance(data, dict):
            return f"{file} does not parse: not a mapping"
        loaded[path] = cast(dict[str, object], data or {})
    return loaded


def _detect(
    fields: Mapping[str, JsonValue],
    sidecars: Mapping[str, dict[str, object] | None],
    body: str,
    spellings: Sequence[Spelling],
) -> tuple[dict[SkillFeature, JsonValue], set[_Place]]:
    """The features that the source uses, and the places that spell them."""
    found: dict[SkillFeature, JsonValue] = {}
    consumed: set[_Place] = set()
    for spelling in spellings:
        at = spelling.at
        value = (
            _lookup(fields, (at.key,)) if isinstance(at, FrontmatterKey) else _lookup(sidecars[at.path], at.selector)
        )
        if value is _ABSENT:
            continue
        kind = FEATURE_RULES[spelling.feature].kind
        if kind is FeatureKind.FLAG:
            # A value that does not mean "on" is not a use of the feature: it stays as the author wrote it.
            if _same(spelling.feature, value, spelling.on):
                consumed.add(at)
                found[spelling.feature] = True
            continue
        parsed = _list_value(value) if kind is FeatureKind.LIST else value if isinstance(value, str) else None
        if parsed is not None:
            consumed.add(at)
            found.setdefault(spelling.feature, cast(JsonValue, parsed))
    for feature, rule in FEATURE_RULES.items():
        if rule.pattern is not None and rule.pattern.search(body):
            found[feature] = True
    return found, consumed


class _Report:
    def __init__(self) -> None:
        self.reasons: list[str] = []
        self.notes: list[str] = []

    def refuse(self, sentence: str, readers: Sequence[Reader]) -> None:
        """Block for the readers that are configurable on this machine, note the others."""
        here = [r.host_id for r in readers if r.configurable]
        away = [r.host_id for r in readers if not r.configurable]
        if here:
            self.reasons.append(sentence.format(", ".join(here)))
        if away:
            self.notes.append(sentence.format(", ".join(away)) + " (not detected)")


def _place(
    found: Mapping[SkillFeature, JsonValue], readers: Sequence[Reader], report: _Report
) -> dict[_Place, _Placement]:
    placements: dict[_Place, _Placement] = {}
    for feature in SkillFeature:
        if feature not in found:
            continue
        rule = FEATURE_RULES[feature]
        lacking: list[Reader] = []
        for reader in readers:
            if rule.kind is FeatureKind.BODY:
                if feature not in reader.syntax.body_tokens:
                    lacking.append(reader)
                continue
            spelling = reader.syntax.spelling(feature)
            if spelling is None:
                lacking.append(reader)
                continue
            if rule.kind is FeatureKind.FLAG:
                value: JsonValue = list(spelling.on) if isinstance(spelling.on, tuple) else spelling.on
            else:
                value = found[feature]
            first = placements.setdefault(spelling.at, _Placement(feature, value, reader.host_id))
            if first.value != value:
                report.reasons.append(
                    f"{first.host_id} and {reader.host_id} need different values for {_where(spelling.at)}"
                )
        if not lacking:
            continue
        if rule.loss is LossPolicy.BLOCK:
            report.refuse(f"{feature} is not available in {{}}", lacking)
        else:
            report.notes.append(f"{feature} is lost for {', '.join(r.host_id for r in lacking)}")
    return placements


def _check_rules(skill_id: str, description: object, readers: Sequence[Reader], report: _Report) -> None:
    refused = [r for r in readers if r.syntax.name_pattern and not r.syntax.name_pattern.fullmatch(skill_id)]
    escaped = skill_id.replace("{", "{{").replace("}", "}}")
    report.refuse(f"name {escaped} is not valid in {{}}", refused)
    if not isinstance(description, str) or not description.strip():
        report.refuse("no description (required by {})", [r for r in readers if r.syntax.requires_description])
        return
    for limit in sorted({r.syntax.description_max for r in readers if r.syntax.description_max is not None}):
        if len(description) > limit:
            hosts = ", ".join(r.host_id for r in readers if r.syntax.description_max == limit)
            report.notes.append(f"description longer than {limit} characters for {hosts}")


def _frontmatter_output(
    fields: Mapping[str, JsonValue], skill_id: str, placements: Mapping[_Place, _Placement], consumed: set[_Place]
) -> dict[str, JsonValue]:
    placed = {at.key: p for at, p in placements.items() if isinstance(at, FrontmatterKey)}
    dropped = {at.key for at in consumed if isinstance(at, FrontmatterKey)}
    out: dict[str, JsonValue] = {} if "name" in fields else {"name": skill_id}
    for key, value in fields.items():
        if key == "name":
            out[key] = skill_id
        elif key in placed:
            # Keep the spelling of the source when it means the same.
            out[key] = value if _same(placed[key].feature, value, placed[key].value) else placed[key].value
        elif key not in dropped:
            out[key] = value
    for key, placement in placed.items():
        out.setdefault(key, placement.value)
    return out


def _sidecar_overrides(
    sidecars: Mapping[str, dict[str, object] | None],
    placements: Mapping[_Place, _Placement],
    consumed: set[_Place],
) -> list[tuple[str, bytes | None]]:
    overrides: list[tuple[str, bytes | None]] = []
    for path, before in sidecars.items():
        after = copy.deepcopy(before or {})
        for at in consumed:
            if isinstance(at, SidecarKey) and at.path == path:
                _delete(after, at.selector)
        for at, placement in placements.items():
            if isinstance(at, SidecarKey) and at.path == path:
                _assign(after, at.selector, placement.value)
        if after == (before or {}):
            continue
        if not after:
            overrides.append((path, None))
            continue
        text = yaml.safe_dump(after, sort_keys=False, allow_unicode=True)  # pyright: ignore[reportUnknownMemberType]
        overrides.append((path, text.encode("utf-8")))
    return overrides


def convert_skill(
    source: Path, skill_id: str, readers: Sequence[Reader], known: Sequence[SkillSyntax]
) -> SkillConversion:
    """The byte overrides, notes and block reason for one source folder and the hosts that read its copy.

    `known` is the syntax of every registered host: it says how the source can spell a feature.
    """
    skill_file = source / "SKILL.md"
    try:
        split = split_frontmatter(skill_file.read_bytes())
    except CodecError as exc:
        return SkillConversion(blocked=f"{skill_file} has invalid frontmatter: {exc}")
    fields = split.fields or {}
    spellings = tuple(dict.fromkeys(spelling for syntax in known for spelling in syntax.spellings))
    sidecars = _load_sidecars(source, spellings)
    if isinstance(sidecars, str):
        return SkillConversion(blocked=sidecars)
    found, consumed = _detect(fields, sidecars, split.body.decode("utf-8", errors="replace"), spellings)
    report = _Report()
    if SkillFeature.MANUAL_ONLY in found and SkillFeature.USER_HIDDEN in found:
        report.reasons.append("manual-only and user-hidden together turn off every invocation")
    placements = _place(found, readers, report)
    _check_rules(skill_id, fields.get("description"), readers, report)
    if report.reasons:
        return SkillConversion(notes=tuple(report.notes), blocked="; ".join(report.reasons))

    out = _frontmatter_output(fields, skill_id, placements, consumed)
    if fields.get("name") not in (None, "", skill_id):
        report.notes.append(f"name set to {skill_id}")
    overrides = _sidecar_overrides(sidecars, placements, consumed)
    if split.fields is None or list(out.items()) != list(fields.items()):
        overrides.append(("SKILL.md", render_frontmatter(out, split.body, split.newline)))
    return SkillConversion(overrides=tuple(sorted(overrides)), notes=tuple(report.notes))
