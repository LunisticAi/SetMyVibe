from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import (
    Artifact,
    EnvRef,
    Hook,
    HookEvent,
    Instructions,
    InvalidInputError,
    LegacyEntry,
    McpServer,
    MergeRule,
    RawSetting,
    Resource,
    Setting,
    Skill,
    Vibe,
)


def _resources() -> tuple[Resource, ...]:
    return (
        McpServer(name="m", command="x", args=("a",), env={"T": EnvRef("T"), "L": "info"}, hosts=("codex",)),
        McpServer(name="h", url="https://x.invalid", headers={"A": EnvRef("A_B")}),
        Skill(id="s", source=Path("/abs/s").absolute(), sources={"codex": Path("/abs/c").absolute()}),
        Hook(
            id="k",
            event=HookEvent.STOP,
            command=("python", "{artifact}"),
            artifacts={"*": Artifact(filename="a.py", content=b"\xff\xfe\x00")},
        ),
        Instructions(id="i", content="hello"),
        Setting(key="claude.env", value={"A": "1"}),
        RawSetting(host="codex", file="config", selector=("a", 0), value=[1], merge=MergeRule.LIST_ADD),
    )


def test_owner_rule() -> None:
    with pytest.raises(InvalidInputError):
        Vibe(owner="Bad Owner", resources=())
    Vibe(owner="user", resources=())


def test_duplicate_resource_ids_raise() -> None:
    server = McpServer(name="m", command="x")
    with pytest.raises(InvalidInputError):
        Vibe(owner="o", resources=(server, server))


def test_digest_is_stable_and_order_sensitive() -> None:
    a = McpServer(name="a", command="x")
    b = McpServer(name="b", command="x")
    assert Vibe(owner="o", resources=(a, b)).digest() == Vibe(owner="o", resources=(a, b)).digest()
    assert Vibe(owner="o", resources=(a, b)).digest() != Vibe(owner="o", resources=(b, a)).digest()


def test_json_round_trip() -> None:
    vibe = Vibe(owner="o", resources=_resources())
    assert Vibe.from_json(vibe.to_json()) == vibe


def test_legacy_not_serialized() -> None:
    legacy = LegacyEntry(host="codex", file="config", selector=("a",), match={})
    with_legacy = Vibe(owner="o", resources=(), legacy=(legacy,))
    assert with_legacy.to_json() == Vibe(owner="o", resources=()).to_json()
    assert Vibe.from_json(with_legacy.to_json()).legacy == ()


def test_legacy_entry_matches_a_mapping_subset() -> None:
    entry = LegacyEntry(host="codex", file="config", selector=("a",), match={"name": "old", "kind": 1})
    assert entry.matches({"name": "old", "kind": 1, "extra": True})
    assert not entry.matches({"name": "old"})
    assert not entry.matches({"name": "old", "kind": 2})
    assert not entry.matches("old")
    assert LegacyEntry(host="codex", file="config", selector=("a",), match={}).matches({})
