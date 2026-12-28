from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import Env, JsonValue
from setmyvibe.domains.configuration.operations.journal import (
    CliMutation,
    FileMutation,
    Journal,
    JournalState,
    TreeMutation,
    append_progress,
    delete_journal,
    list_journals,
    load_journal,
    mutation_from_json,
    new_operation_id,
    read_progress,
    set_state,
    stage_path,
    write_journal,
)
from setmyvibe.domains.configuration.operations.state import StatePaths
from tests.fakes.services import real_services


def _paths(tmp_path: Path) -> StatePaths:
    return StatePaths(Env(os="linux", home=tmp_path, vars={"SETMYVIBE_STATE_DIR": str(tmp_path / "s")}, cwd=tmp_path))


def _journal(op: str) -> Journal:
    return Journal(
        operation_id=op,
        created_at="t",
        state=JournalState.PREPARED,
        mutations=(
            FileMutation(
                index=0, destination=Path("/a"), expected_prior_hash=None, desired_hash="h", stage_path=Path("/s")
            ),
            TreeMutation(
                index=1,
                operation="place",
                destination=Path("/t"),
                spec={"source": "/src", "mode": "symlink", "store": "/st"},
                expected_prior_state=None,
                desired_state="x",
                hints={"files": {}, "store": "/st"},
            ),
            CliMutation(
                index=2,
                argv=("claude", "mcp"),
                cwd=None,
                inverse_argv=("claude", "mcp", "remove"),
                inverse_cwd=Path("/p"),
                observe_path=Path("/c.json"),
                observe_selector=("mcpServers", "x"),
                expected_present=True,
                expected_after={"a": 1},
            ),
        ),
        ledger_after={"schema": 1},
        host_roots=(Path("/r"),),
    )


def test_round_trip_each_mutation_kind(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    journal = _journal(new_operation_id())
    write_journal(paths, journal, real_services())
    assert load_journal(paths, journal.operation_id) == journal
    set_state(paths, journal.operation_id, JournalState.VERIFIED, real_services())
    assert load_journal(paths, journal.operation_id).state is JournalState.VERIFIED


def test_progress_append_and_read(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    assert read_progress(paths, "op") == []
    append_progress(paths, "op", 0)
    append_progress(paths, "op", 1)
    assert read_progress(paths, "op") == [0, 1]


def test_truncated_progress_line_is_ignored(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    append_progress(paths, "op", 0)
    with (paths.journal / "op" / "progress.jsonl").open("ab") as handle:
        handle.write(b'{"commit')
    assert read_progress(paths, "op") == [0]


def test_list_is_sorted_and_delete(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    for op in ("b", "a", "c"):
        write_journal(paths, _journal(op), real_services())
    assert list_journals(paths) == ["a", "b", "c"]
    delete_journal(paths, "b")
    assert list_journals(paths) == ["a", "c"]
    assert stage_path(paths, "a", 3) == paths.journal / "a" / "stage" / "3"


@pytest.mark.parametrize(
    "raw",
    [[], {"operation_id": "o", "created_at": "t", "state": "prepared", "mutations": [[]]}],
    ids=["journal", "mutation"],
)
def test_a_value_that_is_not_a_mapping_is_rejected(raw: JsonValue) -> None:
    with pytest.raises(ValueError, match="mapping"):
        Journal.from_json(raw)


def test_an_unknown_mutation_kind_is_rejected() -> None:
    with pytest.raises(ValueError, match="other"):
        mutation_from_json({"index": 0, "kind": "other"})


def test_operation_ids_sort_by_time() -> None:
    ids = [new_operation_id() for _ in range(3)]
    assert ids == sorted(ids)


def test_operation_ids_sort_by_creation_on_a_coarse_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    # The Windows clock can return the same microsecond for several calls in a row.
    monkeypatch.setattr(
        "setmyvibe.domains.configuration.operations.journal.time.time_ns", lambda: 1_700_000_000_123_456_000
    )
    ids = [new_operation_id() for _ in range(5)]
    assert ids == sorted(ids)
    assert len({i.split("-")[0] for i in ids}) == 5
