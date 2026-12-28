from __future__ import annotations

from pathlib import Path

from setmyvibe.contracts import USER, Location, ResourceKind, Strategy
from setmyvibe.domains.configuration.contracts import Change, ChangeStatus, Plan


def _change(rid: str, status: ChangeStatus) -> Change:
    return Change(
        owner="o",
        resource_id=rid,
        kind=ResourceKind.MCP,
        host_ids=("fake",),
        scope=USER,
        location=Location(strategy=Strategy.FILE, path=Path("/x")),
        status=status,
    )


def _plan(take_over: frozenset[str] = frozenset()) -> Plan:
    changes = (
        _change("mcp:a", ChangeStatus.CREATE),
        _change("mcp:b", ChangeStatus.CONFLICT),
        _change("mcp:c", ChangeStatus.BLOCKED),
        _change("mcp:d", ChangeStatus.KEEP),
        _change("mcp:e", ChangeStatus.REMOVE),
    )
    return Plan(
        owner="o", vibe=None, scope=USER, host_ids=("fake",), changes=changes, next_steps=(), take_over=take_over
    )


def test_summary_counts() -> None:
    summary = _plan().summary()
    assert summary["create"] == 1 and summary["conflict"] == 1 and summary["blocked"] == 1
    assert summary["keep"] == 1 and summary["remove"] == 1 and summary["update"] == 0 and summary["adopt"] == 0


def test_writes_include_conflict_only_when_taken_over() -> None:
    assert [c.resource_id for c in _plan().writes] == ["mcp:a", "mcp:e"]
    assert [c.resource_id for c in _plan(frozenset({"mcp:b"})).writes] == ["mcp:a", "mcp:b", "mcp:e"]


def test_filters() -> None:
    plan = _plan()
    assert [c.resource_id for c in plan.conflicts] == ["mcp:b"]
    assert [c.resource_id for c in plan.blocked] == ["mcp:c"]
