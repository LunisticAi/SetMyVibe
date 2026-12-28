from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import USER, InvalidInputError, Scope, ScopeKind


def test_user_key() -> None:
    assert USER.key() == "user"


def test_relative_project_raises() -> None:
    with pytest.raises(InvalidInputError):
        Scope(kind=ScopeKind.PROJECT, project=Path("relative"))


def test_local_variant_key(tmp_path: Path) -> None:
    scope = Scope(kind=ScopeKind.PROJECT, project=tmp_path, variant="local")
    assert scope.key() == f"project:{tmp_path.as_posix()}#local"
    assert Scope(kind=ScopeKind.PROJECT, project=tmp_path).key() == f"project:{tmp_path.as_posix()}"


def test_variant_with_user_raises() -> None:
    with pytest.raises(InvalidInputError):
        Scope(kind=ScopeKind.USER, variant="local")


def test_unknown_variant_raises(tmp_path: Path) -> None:
    with pytest.raises(InvalidInputError):
        Scope(kind=ScopeKind.PROJECT, project=tmp_path, variant="x")
