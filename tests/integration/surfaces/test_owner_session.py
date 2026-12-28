"""The owner API for synchronous callers: setmyvibe.session(), alone and inside another Stackemic application."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from stackemic import GET, BaseModel, Stack, Stackemic
from stackemic.adapters.cli import TyperAdapter  # pyright: ignore[reportMissingImports]  # the app.py adapter
from stackemic.core.errors.types import StackemicError
from stackemic.databases import SQLite
from stackemic.tooling.testing.helpers import LifespanTestClient

from setmyvibe import session
from setmyvibe.contracts import ERROR_CLASSES
from setmyvibe.policies import POLICY_DEFAULTS
from tests.integration.surfaces.helpers import home


def _skill(project: Path) -> dict[str, Any]:
    folder = project / ".agents" / "skills" / "doc"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("---\nname: doc\ndescription: The doc skill.\n---\nUse it.\n")
    return {"owner": "docsdoc", "skill": [{"id": "doc", "source": folder.as_posix()}]}


def _apply(configuration: Any, project: Path, vibe: dict[str, Any]) -> dict[str, Any]:
    args: dict[str, Any] = {"host": ["claude", "codex"], "scope": "project", "project": str(project), "vibe": vibe}
    preview = configuration.apply(**args)
    return configuration.apply(**args, expect=preview["plan_digest"])


def test_session_runs_without_a_lifespan_of_the_caller(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    vibe = _skill(project)
    with session() as owner:
        applied = _apply(owner.configuration, project, vibe)
        assert applied["applied"] is True
        statuses = {c["location"]["path"]: c["status"] for c in applied["changes"]}
        assert statuses[(project / ".agents" / "skills" / "doc").as_posix()] == "keep"
        assert statuses[(project / ".claude" / "skills" / "doc").as_posix()] == "create"
        again = owner.configuration.plan(host=["claude", "codex"], scope="project", project=str(project), vibe=vibe)
        assert {c["status"] for c in again["changes"]} == {"keep"}
        status = owner.configuration.status(owner="docsdoc", scope="project", project=str(project))
        assert status["pending_journals"] == [] and {r["state"] for r in status["rows"]} == {"ok"}
    assert not (home() / ".claude").exists()


def test_sessions_print_nothing_of_their_own(tmp_path: Path) -> None:
    # A new process has no logging configuration of pytest, which would hide a report on stderr.
    code = "from setmyvibe import session\nfor _ in range(2):\n    with session():\n        print('open')\n"
    runtime_dir = tmp_path / "xdg-runtime"
    runtime_dir.mkdir(mode=0o700)
    result = subprocess.run(
        [sys.executable, "-c", code],
        env={**os.environ, "XDG_RUNTIME_DIR": str(runtime_dir)},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, "open\nopen\n", "")


def _fail(kind: str, error: Exception) -> None:
    """Leave a session() block with an operation error ("operation") or with `error` ("caller")."""
    with session() as owner:
        if kind == "operation":
            owner.configuration.plan(host=["nope"], scope="user", vibe={"owner": "x"})
        raise error


def test_an_operation_error_leaves_the_block_with_its_code() -> None:
    with pytest.raises(StackemicError) as info:
        _fail("operation", RuntimeError("not reached"))
    assert info.value.code == "invalid_input"


def test_a_caller_error_leaves_the_block_as_the_same_object() -> None:
    error = RuntimeError("boom")
    with pytest.raises(RuntimeError) as info:
        _fail("caller", error)
    assert info.value is error


class Host(Stack(BaseModel)):
    @GET
    def install(self, project: str) -> dict[str, Any]:
        with session() as owner:
            return _apply(owner.configuration, Path(project), _skill(Path(project)))

    @GET
    def fail(self, kind: str) -> dict[str, Any]:
        error = RuntimeError("boom")
        try:
            _fail(kind, error)
        except StackemicError as caught:
            return {"type": "StackemicError", "code": caught.code}
        except RuntimeError as caught:
            return {"type": "RuntimeError", "same": caught is error}
        return {}


def _host() -> Stackemic:
    return Stackemic(
        "host",
        stacks=[Host],
        database=SQLite(":memory:"),
        adapters=[TyperAdapter()],
        error_mappings={cls: {"status": cls.status} for cls in ERROR_CLASSES},
        policy_defaults=POLICY_DEFAULTS,
    )


def test_session_runs_inside_another_stackemic_application(tmp_path: Path) -> None:
    host = _host()
    project = tmp_path / "proj"
    with LifespanTestClient(host.app):
        result = host.stack(Host).install(project=str(project))
    assert result["applied"] is True
    assert (project / ".claude" / "skills" / "doc" / "SKILL.md").exists()


def test_errors_leave_the_block_as_they_are_inside_another_stackemic_application() -> None:
    host = _host()
    with LifespanTestClient(host.app):
        operation = host.stack(Host).fail(kind="operation")
        caller = host.stack(Host).fail(kind="caller")
    assert operation == {"type": "StackemicError", "code": "invalid_input"}
    assert caller == {"type": "RuntimeError", "same": True}
