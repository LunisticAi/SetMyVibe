from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import USER, InvalidInputError
from setmyvibe.domains.configuration.engine.selection import scope_for


@pytest.mark.parametrize(
    ("project", "folder"),
    [
        (None, "caller"),
        (".", "caller"),
        ("sub", "caller/sub"),
        ("../other", "other"),
        ("~", "home"),
        ("~/repo", "home/repo"),
    ],
)
def test_project_folder_is_read_from_the_side_of_the_caller(project: str | None, folder: str, tmp_path: Path) -> None:
    scope = scope_for("project", project, workspace=tmp_path / "caller", home=tmp_path / "home")
    assert scope.project == (tmp_path / folder).resolve()


def test_user_scope_takes_no_project(tmp_path: Path) -> None:
    assert scope_for("user", None, workspace=tmp_path, home=tmp_path) == USER
    with pytest.raises(InvalidInputError):
        scope_for("user", ".", workspace=tmp_path, home=tmp_path)
