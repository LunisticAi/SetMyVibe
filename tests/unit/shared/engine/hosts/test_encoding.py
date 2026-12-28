from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import EnvRef, Scope, ScopeKind
from setmyvibe.shared.engine.hosts import encoding
from setmyvibe.shared.engine.hosts.antigravity import ANTIGRAVITY
from setmyvibe.shared.engine.hosts.base import Unsupported
from setmyvibe.shared.engine.hosts.encoding import env_name_if_reference, resolve_literal_values
from tests.fakes.ctx import make_ctx


def _project(tmp_path: Path) -> Scope:
    return Scope(kind=ScopeKind.PROJECT, project=tmp_path / "p")


def test_literals_pass_through_in_both_scopes(tmp_path: Path) -> None:
    for scope in (Scope(kind=ScopeKind.USER), _project(tmp_path)):
        ctx = make_ctx(ANTIGRAVITY, tmp_path, scope=scope)
        assert resolve_literal_values({"A": "1"}, ctx, "Host") == ({"A": "1"}, ())


def test_user_scope_resolves_from_environment(tmp_path: Path) -> None:
    ctx = make_ctx(ANTIGRAVITY, tmp_path, vars={"T": "val"})
    values, notes = resolve_literal_values({"K": EnvRef("T"), "L": "x"}, ctx, "Host")
    assert values == {"K": "val", "L": "x"}
    assert notes == ("inlined T from environment (Host has no environment-variable syntax)",)


def test_user_scope_blocks_an_unset_variable(tmp_path: Path) -> None:
    with pytest.raises(Unsupported, match="T is not set in the environment"):
        resolve_literal_values({"K": EnvRef("T")}, make_ctx(ANTIGRAVITY, tmp_path), "Host")


def test_project_scope_never_inlines(tmp_path: Path) -> None:
    ctx = make_ctx(ANTIGRAVITY, tmp_path, scope=_project(tmp_path), vars={"T": "val"})
    with pytest.raises(Unsupported, match="refusing to inline T into a project file"):
        resolve_literal_values({"K": EnvRef("T")}, ctx, "Host")


def test_an_invalid_reference_name_stays_literal() -> None:
    assert env_name_if_reference("${not a name}", "${", "}") == "${not a name}"


def test_other_errors_of_a_reference_are_not_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(name: str) -> EnvRef:
        raise RuntimeError("boom")

    monkeypatch.setattr(encoding, "EnvRef", broken)
    with pytest.raises(RuntimeError, match="boom"):
        env_name_if_reference("${T}", "${", "}")
