from __future__ import annotations

import json
from pathlib import Path

import pytest

from setmyvibe.contracts import Env, JsonValue
from setmyvibe.domains.configuration.operations.journal import (
    CliMutation,
    FileMutation,
    Journal,
    JournalState,
    Mutation,
    TreeMutation,
)
from setmyvibe.domains.configuration.operations.rollback import RollbackConflict, rollback_mutations
from setmyvibe.shared.engine.hashing import content_hash
from tests.conftest import FakeCli
from tests.fakes.services import current_env, real_services

# The value setmyvibe gave to the CLI, and a different value that the CLI stored.
_WRITTEN: JsonValue = {"type": "stdio", "command": "x"}
_STORED: JsonValue = {"type": "stdio", "command": "x", "extra": True}


def test_undo_of_an_unlinked_place_removes_its_store_entry(tmp_path: Path) -> None:
    # A crash between the store write and the link of a place leaves a store entry without a home link.
    env = current_env()
    store = env.skill_store_entry("o", "sk", tmp_path / "skills" / "sk")
    store.mkdir(parents=True)
    (store / "SKILL.md").write_text("---\nname: sk\n---\n")
    store_text = store.as_posix()
    mutation = TreeMutation(
        index=0,
        operation="place",
        destination=tmp_path / "skills" / "sk",
        spec={"source": (tmp_path / "src").as_posix(), "mode": "symlink", "store": store_text},
        expected_prior_state=None,
        desired_state="unused",
        hints={"mode": "symlink", "target": store_text, "source": "", "store": store_text, "files": {}},
    )
    journal = Journal(
        operation_id="op",
        created_at="2026-12-05T00:00:00Z",
        state=JournalState.COMMITTING,
        mutations=(mutation,),
        ledger_after={},
        host_roots=(),
    )
    rollback_mutations(journal, [], real_services(env))
    assert not store.exists()
    assert not (env.skill_store_dir() / "o").exists()


def _journal(*mutations: Mutation) -> Journal:
    return Journal(
        operation_id="op",
        created_at="2026-12-12T00:00:00Z",
        state=JournalState.COMMITTING,
        mutations=mutations,
        ledger_after={},
        host_roots=(),
    )


def _claude_json(env: Env, *names: str) -> Path:
    path = env.home / ".claude.json"
    path.write_text(json.dumps({"mcpServers": {name: _STORED for name in names}}), encoding="utf-8")
    return path


def _cli_mutation(index: int, path: Path, name: str = "s") -> CliMutation:
    return CliMutation(
        index=index,
        argv=("claude", "mcp", "add-json", "--scope", "user", name, json.dumps(_WRITTEN)),
        cwd=None,
        inverse_argv=("claude", "mcp", "remove", "--scope", "user", name),
        inverse_cwd=None,
        observe_path=path,
        observe_selector=("mcpServers", name),
        expected_present=True,
        expected_after=_WRITTEN,
    )


def _servers(path: Path) -> dict[str, object]:
    return json.loads(path.read_text(encoding="utf-8"))["mcpServers"]


def test_committed_cli_entry_that_does_not_match_is_a_conflict(fake_cli: FakeCli) -> None:
    env = current_env()
    path = _claude_json(env, "s")
    with pytest.raises(RollbackConflict) as caught:
        rollback_mutations(_journal(_cli_mutation(0, path)), [0], real_services(env))
    assert str(path) in str(caught.value)
    assert '["mcpServers", "s"]' in str(caught.value)
    assert _servers(path) == {"s": _STORED}
    assert fake_cli.calls() == []


def test_uncertain_cli_entry_that_does_not_match_is_left_alone(fake_cli: FakeCli) -> None:
    # The mutation after the last committed one may not have run: the entry is not proof of a write.
    env = current_env()
    path = _claude_json(env, "s")
    rollback_mutations(_journal(_cli_mutation(0, path)), [], real_services(env))
    assert _servers(path) == {"s": _STORED}
    assert fake_cli.calls() == []


def test_rollback_undoes_the_rest_and_names_every_entry_that_stays(fake_cli: FakeCli) -> None:
    env = current_env()
    path = _claude_json(env, "s", "t")
    created = env.home / "created.json"
    created.write_bytes(b"{}\n")
    file_mutation = FileMutation(
        index=1, destination=created, expected_prior_hash=None, desired_hash=content_hash(b"{}\n")
    )
    journal = _journal(_cli_mutation(0, path, "s"), file_mutation, _cli_mutation(2, path, "t"))
    with pytest.raises(RollbackConflict) as caught:
        rollback_mutations(journal, [0, 1, 2], real_services(env))
    assert '["mcpServers", "s"]' in str(caught.value) and '["mcpServers", "t"]' in str(caught.value)
    assert not created.exists()
    assert _servers(path) == {"s": _STORED, "t": _STORED}
