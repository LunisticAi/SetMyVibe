"""Configuration.render: the entry that an agent keeps for each MCP server of a vibe, without a write."""

from __future__ import annotations

import json
import tomllib
from typing import Any

import jsonschema
import pytest
from stackemic.core.errors.types import StackemicError

from setmyvibe import session
from setmyvibe.shared.engine.envelope import load_schema
from tests.integration.surfaces.helpers import home

VIBE: dict[str, Any] = {
    "owner": "shop",
    "mcp": [{"name": "shop-support", "command": "shop-mcp", "args": ["--stdio"], "env": {"TOKEN": "t0k3n"}}],
}


def _files() -> list[str]:
    return sorted(p.relative_to(home()).as_posix() for p in home().rglob("*") if p.is_file())


def _select(document: Any, selector: list[Any]) -> Any:
    for key in selector:
        document = document[key]
    return document


def test_render_shows_the_entry_that_apply_writes_and_writes_nothing() -> None:
    (home() / ".codex").mkdir()
    with session() as owner:
        rendered = owner.configuration.render(host="codex", vibe=VIBE)
        jsonschema.validate(rendered, load_schema())
        assert rendered["host_id"] == "codex" and rendered["display_name"]
        assert _files() == []
        [entry] = rendered["entries"]
        assert entry["resource_id"] == "mcp:shop-support"
        assert entry["value"]["env"] == {"TOKEN": "t0k3n"}
        preview = owner.configuration.apply(host=["codex"], vibe=VIBE)
        owner.configuration.apply(host=["codex"], vibe=VIBE, expect=preview["plan_digest"])
    written = tomllib.loads((home() / ".codex" / "config.toml").read_text(encoding="utf-8"))
    assert entry["location"]["path"] == (home() / ".codex" / "config.toml").as_posix()
    assert _select(written, entry["location"]["selector"]) == entry["value"]


def test_render_works_for_an_agent_that_is_not_installed() -> None:
    with session() as owner:
        rendered = owner.configuration.render(host="cursor", vibe=VIBE)
    [entry] = rendered["entries"]
    assert entry["location"]["selector"][-1] == "shop-support"
    assert json.dumps(entry["value"])
    assert _files() == []


def test_render_refuses_an_unknown_agent() -> None:
    with session() as owner, pytest.raises(StackemicError) as info:
        owner.configuration.render(host="nope", vibe=VIBE)
    assert info.value.code == "invalid_input"
