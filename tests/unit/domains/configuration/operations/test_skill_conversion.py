from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path

import pytest
import yaml

from setmyvibe.contracts import ResourceKind
from setmyvibe.domains.configuration.operations.skill_conversion import (
    Reader,
    SkillConversion,
    convert_skill,
    split_list,
)
from setmyvibe.shared.engine.codecs.frontmatter import split_frontmatter
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders
from setmyvibe.shared.engine.hosts.registry import BUILTIN_HOSTS
from setmyvibe.shared.engine.skill_syntax import FrontmatterKey, SkillFeature, SkillSyntax, Spelling


def _syntaxes() -> dict[str, SkillSyntax]:
    result: dict[str, SkillSyntax] = {}
    for host in BUILTIN_HOSTS:
        handler = host.handler(ResourceKind.SKILL)
        assert isinstance(handler, SkillFolders)
        result[host.id] = handler.syntax
    return result


SYNTAXES = _syntaxes()
KNOWN = tuple(SYNTAXES.values())
DESCRIPTION = "name: sk\ndescription: Test skill."
SIDECAR = "agents/openai.yaml"
POLICY = "policy:\n  allow_implicit_invocation: false\n"


def _source(tmp_path: Path, frontmatter: str = "", body: str = "Body.\n", files: Mapping[str, str] = {}) -> Path:
    folder = tmp_path / "sk"
    folder.mkdir()
    text = f"---\n{DESCRIPTION}\n{frontmatter}---\n{body}"
    (folder / "SKILL.md").write_text(text, encoding="utf-8", newline="\n")
    for rel, content in files.items():
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_text(content, encoding="utf-8", newline="\n")
    return folder


def _raw(tmp_path: Path, text: str) -> Path:
    folder = tmp_path / "sk"
    folder.mkdir()
    (folder / "SKILL.md").write_text(text, encoding="utf-8", newline="\n")
    return folder


def _convert(source: Path, *hosts: str, skill_id: str = "sk", configurable: bool = True) -> SkillConversion:
    readers = [Reader(host, SYNTAXES[host], configurable) for host in hosts]
    return convert_skill(source, skill_id, readers, KNOWN)


def _fields(result: SkillConversion) -> dict[str, object]:
    data = dict(result.overrides)["SKILL.md"]
    assert data is not None
    return dict(split_frontmatter(data).fields or {})


def _yaml(result: SkillConversion, path: str = SIDECAR) -> object:
    data = dict(result.overrides)[path]
    assert data is not None
    return yaml.safe_load(data)


def test_standard_source_for_standard_readers_has_no_override(tmp_path: Path) -> None:
    assert _convert(_source(tmp_path), "amp", "codex", "kiro") == SkillConversion()


def test_claude_manual_only_for_codex_and_opencode(tmp_path: Path) -> None:
    source = _source(tmp_path, "disable-model-invocation: true\n")
    result = _convert(source, "codex", "opencode")
    assert [rel for rel, _ in result.overrides] == [SIDECAR]
    assert _yaml(result) == {"policy": {"allow_implicit_invocation": False}}
    assert result.blocked is None


def test_codex_sidecar_for_claude(tmp_path: Path) -> None:
    result = _convert(_source(tmp_path, files={SIDECAR: POLICY}), "claude")
    assert _fields(result)["disable-model-invocation"] is True
    assert dict(result.overrides)[SIDECAR] is None


def test_sidecar_keeps_other_keys(tmp_path: Path) -> None:
    source = _source(tmp_path, files={SIDECAR: "interface:\n  display_name: X\n" + POLICY})
    assert _yaml(_convert(source, "claude")) == {"interface": {"display_name": "X"}}


def test_claude_manual_only_for_devin_writes_triggers(tmp_path: Path) -> None:
    result = _convert(_source(tmp_path, "disable-model-invocation: true\n"), "devin")
    assert _fields(result)["triggers"] == ["user"]
    assert "disable-model-invocation" not in _fields(result)


def test_warn_loss_drops_the_key_and_notes(tmp_path: Path) -> None:
    result = _convert(_source(tmp_path, "allowed-tools: Read\n"), "codex")
    assert "allowed-tools" not in _fields(result)
    assert result.notes == ("pre-approved-tools is lost for codex",)


def test_block_loss_for_a_configurable_reader(tmp_path: Path) -> None:
    result = _convert(_source(tmp_path, "disable-model-invocation: true\n"), "cline")
    assert result.blocked == "manual-only is not available in cline"


def test_block_loss_for_an_undetected_reader_is_a_note(tmp_path: Path) -> None:
    result = _convert(_source(tmp_path, "disable-model-invocation: true\n"), "cline", configurable=False)
    assert result.blocked is None
    assert result.notes == ("manual-only is not available in cline (not detected)",)


def test_same_meaning_keeps_the_source_spelling(tmp_path: Path) -> None:
    assert _convert(_source(tmp_path, "allowed-tools: Read Grep\n"), "claude") == SkillConversion()


@pytest.mark.parametrize(
    "line", ["disable-model-invocation: false", "user-invocable: true", "context: other", 'context: "forked"']
)
def test_a_flag_that_is_not_on_stays(tmp_path: Path, line: str) -> None:
    assert _convert(_source(tmp_path, line + "\n"), "claude", "codex") == SkillConversion()


def test_split_list() -> None:
    assert split_list("Read, Bash(git *)") == ["Read", "Bash(git *)"]
    assert split_list("Read Grep") == ["Read", "Grep"]


def test_name_is_set_to_the_skill_id(tmp_path: Path) -> None:
    result = _convert(_raw(tmp_path, "---\nname: other\ndescription: D.\n---\n"), "amp")
    assert _fields(result)["name"] == "sk"
    assert result.notes == ("name set to sk",)


def test_missing_name_is_inserted_first(tmp_path: Path) -> None:
    result = _convert(_raw(tmp_path, "---\ndescription: D.\n---\n"), "amp")
    assert list(_fields(result)) == ["name", "description"]
    assert result.notes == ()


def test_unknown_keys_stay(tmp_path: Path) -> None:
    result = _convert(_source(tmp_path, "model: opus\nallowed-tools: Read\n"), "codex")
    assert _fields(result)["model"] == "opus"


def test_missing_description_blocks_a_configurable_reader(tmp_path: Path) -> None:
    result = _convert(_raw(tmp_path, "---\nname: sk\n---\n"), "claude", "codex")
    assert result.blocked == "no description (required by codex)"


def test_missing_description_for_claude_only_is_accepted(tmp_path: Path) -> None:
    assert _convert(_raw(tmp_path, "---\nname: sk\n---\n"), "claude") == SkillConversion()


def test_invalid_name_blocks(tmp_path: Path) -> None:
    result = _convert(_source(tmp_path), "copilot", skill_id="My_Skill")
    assert result.blocked == "name My_Skill is not valid in copilot"


def test_name_pattern_must_match_the_whole_id(tmp_path: Path) -> None:
    # A third-party name rule without anchors must not accept an id because a prefix matches.
    syntax = SkillSyntax(name_pattern=re.compile(r"[a-z]+"))
    result = convert_skill(_source(tmp_path), "sk-Two", [Reader("third", syntax, True)], (*KNOWN, syntax))
    assert result.blocked == "name sk-Two is not valid in third"


def test_long_description_notes(tmp_path: Path) -> None:
    source = _raw(tmp_path, f"---\nname: sk\ndescription: {'d' * 1600}\n---\n")
    assert _convert(source, "claude", "codex", "opencode").notes == (
        "description longer than 1024 characters for codex",
        "description longer than 1536 characters for claude",
    )


def test_body_tokens(tmp_path: Path) -> None:
    body = "Use $ARGUMENTS.  \n"
    source = _source(tmp_path, "allowed-tools: Read\n", body=body)
    result = _convert(source, "codex")
    assert "arguments is lost for codex" in result.notes
    data = dict(result.overrides)["SKILL.md"]
    assert data is not None and split_frontmatter(data).body == body.encode()
    assert _convert(source, "kiro").notes == ("pre-approved-tools is lost for kiro",)


def test_manual_only_and_user_hidden_block(tmp_path: Path) -> None:
    source = _source(tmp_path, "disable-model-invocation: true\nuser-invocable: false\n")
    result = _convert(source, "claude")
    assert result.blocked == "manual-only and user-hidden together turn off every invocation"


def test_invalid_frontmatter_blocks(tmp_path: Path) -> None:
    source = _raw(tmp_path, "---\nname: sk\n")
    blocked = _convert(source, "amp").blocked
    assert blocked is not None and blocked.startswith(f"{source / 'SKILL.md'} has invalid frontmatter: ")


@pytest.mark.parametrize("content", ["- a\n", "a: [\n"])
def test_invalid_sidecar_blocks(tmp_path: Path, content: str) -> None:
    source = _source(tmp_path, files={SIDECAR: content})
    blocked = _convert(source, "amp").blocked
    assert blocked is not None and blocked.startswith(f"{source / SIDECAR} does not parse: ")


def test_conflicting_placements_block(tmp_path: Path) -> None:
    first, second = (
        SkillSyntax(spellings=(Spelling(SkillFeature.MANUAL_ONLY, FrontmatterKey("mode"), on),)) for on in ("a", "b")
    )
    readers = [Reader("one", first, True), Reader("two", second, True)]
    result = convert_skill(_source(tmp_path, "mode: a\n"), "sk", readers, (first, second))
    assert result.blocked == "one and two need different values for mode"
