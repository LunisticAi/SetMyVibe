"""Apply the full sandbox vibe and validate every written file against the official schema of its agent."""

from __future__ import annotations

import json
import os
import re
import sys
import tomllib
from pathlib import Path
from typing import Any, cast

import pytest
import yaml
from jsonschema.validators import validator_for

from setmyvibe.contracts import ResourceKind, Scope, ScopeKind
from setmyvibe.integrations.processes import Processes
from setmyvibe.shared.engine.codecs import codec_for
from setmyvibe.shared.engine.codecs.markdown import MarkdownDocument
from setmyvibe.shared.engine.hosts.base import Host, HostContext
from setmyvibe.shared.engine.hosts.registry import all_hosts
from tests.conformance.schemas import TARGETS, Target, load, registry
from tests.fakes.ctx import make_ctx, make_env
from tests.fakes.home import ALL_TOOLS, install_fake_cli
from tests.integration.e2e.sandbox import Sandbox, VibeSpec, scope_args
from tests.integration.e2e.test_adapters import _system_path  # pyright: ignore[reportPrivateUsage]

HOSTS = {host.id: host for host in all_hosts()}
CASES = [(target, scope) for target in TARGETS for scope in target.scopes]
IDS = [f"{t.host_id}-{t.kind.value}-{scope}" for t, scope in CASES]


def _read(path: Path, codec: str) -> Any:
    if codec == "toml":
        return tomllib.loads(path.read_text(encoding="utf-8"))
    if codec == "jsonc":
        document = codec_for(path)(path.read_bytes())
        assert not isinstance(document, MarkdownDocument)
        return document.get(())
    if codec == "yaml":
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    return json.loads(path.read_text(encoding="utf-8"))


def _context(host: Host, box: Sandbox, scope: str) -> HostContext:
    if scope == "user":
        chosen = Scope(kind=ScopeKind.USER)
    else:
        chosen = Scope(kind=ScopeKind.PROJECT, project=box.project, variant="local" if scope == "local" else None)
    return make_ctx(host, box.root, scope=chosen, probe=Processes(make_env(box.root)))


def _top_keys(files: list[Path], codec: str) -> set[str]:
    keys: set[str] = set()
    for path in files:
        if path.exists():
            data = _read(path, codec)
            if isinstance(data, dict):
                keys |= {str(k) for k in cast(dict[str, Any], data)}
    return keys


def _make_manual_only(skill: Path) -> None:
    """The metadata file holds only what SKILL.md cannot say for the agent: a manual-only skill needs it."""
    text = skill.read_text(encoding="utf-8")
    skill.write_text(text.replace("---\n", "---\ndisable-model-invocation: true\n", 1), encoding="utf-8")


@pytest.mark.parametrize(("target", "scope"), CASES, ids=IDS)
def test_written_file_matches_schema(target: Target, scope: str, tmp_path: Path) -> None:
    host = HOSTS[target.host_id]
    bin_dir = tmp_path / "fake-bin"
    install_fake_cli(bin_dir, ALL_TOOLS, sys.executable)
    box = Sandbox(tmp_path / "box", os.pathsep.join([str(bin_dir), *_system_path()]))
    box.seed(host)
    ctx = _context(host, box, scope)
    # Keys that the user already had are not setmyvibe output: the schema check covers only what setmyvibe adds.
    seeded = _top_keys(target.paths(ctx), target.codec)
    if target.kind is ResourceKind.SKILL:
        _make_manual_only(box.skill_source / "SKILL.md")
    box.write_vibe(VibeSpec(http_url="http://127.0.0.1:9/mcp"))
    box.write("apply", "--host", host.id, "--vibe-file", str(box.vibe_path), *scope_args(scope, box.project))
    files = [p for p in target.paths(ctx) if p.exists()]
    assert files, f"no {target.kind.value} file written for {host.id} at the {scope} scope"
    schema = load(target.schema)
    validator = validator_for(schema)(schema, registry=registry())
    for path in files:
        errors = [
            f"{e.json_path}: {e.message}"
            for e in validator.iter_errors(_read(path, target.codec))
            if not _is_seeded(e.message, e.json_path, seeded)
        ]
        assert errors == [], (str(path), errors)


def _is_seeded(message: str, json_path: str, seeded: set[str]) -> bool:
    match = re.fullmatch(r"Additional properties are not allowed \((.*) (?:was|were) unexpected\)", message)
    if json_path != "$" or match is None:
        return False
    return all(name.strip().strip("'") in seeded for name in match.group(1).split(", "))
