from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import Artifact, Edit, Hook, HookEvent, Location, Operation, Strategy
from setmyvibe.shared.engine.hosts.base import Unsupported, shell_command
from setmyvibe.shared.engine.hosts.handlers.hooks import DeclarativeHooks
from tests.fakes.ctx import make_ctx
from tests.fakes.host import FAKE, FAKE_TOML


def test_declarative_entry_and_event_name(tmp_path: Path) -> None:
    ctx = make_ctx(FAKE, tmp_path)
    hook = Hook(id="h", event=HookEvent.USER_PROMPT_SUBMIT, command=("ruff", "check", "a b"))
    (target,) = FAKE.hooks.targets(hook, ctx)
    assert target.operation is Operation.LIST_ADD
    assert target.location.selector == ("hooks", "user_prompt_submit")
    assert target.value == {"command": "ruff check 'a b'"}
    assert target.shell_command == "ruff check 'a b'"


def test_artifact_placeholder_replaced(tmp_path: Path) -> None:
    ctx = make_ctx(FAKE, tmp_path)
    hook = Hook(
        id="h",
        event=HookEvent.STOP,
        command=("python", "{artifact}"),
        artifacts={"*": Artifact(filename="x.py", content=b"print(1)")},
    )
    write, entry = FAKE.hooks.targets(hook, ctx)
    path = tmp_path / "home" / ".fake" / "hooks" / "o" / "x.py"
    assert write.operation is Operation.WRITE_FILE and write.location.path == path and write.value == b"print(1)"
    assert entry.value == {"command": shell_command(("python", str(path)), ctx.env.os)}


def test_unsupported_event_blocked(tmp_path: Path) -> None:
    handler = DeclarativeHooks(
        file=lambda ctx: tmp_path / "h.json",
        events={HookEvent.STOP: "Stop"},
        entry=lambda hook, command, ctx: {},
        artifact_dir=lambda ctx: tmp_path,
    )
    ctx = make_ctx(FAKE, tmp_path)
    hook = Hook(id="h", event=HookEvent.NOTIFICATION, command=("x",))
    assert not handler.supports(hook, ctx).ok
    with pytest.raises(Unsupported, match="no notification hook event"):
        handler.targets(hook, ctx)


def test_command_required(tmp_path: Path) -> None:
    ctx = make_ctx(FAKE, tmp_path)
    hook = Hook(id="h", event=HookEvent.STOP, artifacts={"fake": Artifact(filename="a.py", content=b"")})
    with pytest.raises(Unsupported, match="need a command"):
        FAKE.hooks.targets(hook, ctx)


def test_pre_edits_passed(tmp_path: Path) -> None:
    pre = Edit(
        location=Location(strategy=Strategy.FILE, path=tmp_path / "h.json", selector=("version",)),
        operation=Operation.SET_DEFAULT,
        value=1,
    )
    handler = DeclarativeHooks(
        file=lambda ctx: tmp_path / "h.json",
        events={HookEvent.STOP: "stop"},
        entry=lambda hook, command, ctx: {"c": command},
        artifact_dir=lambda ctx: tmp_path,
        pre_edits=lambda ctx: (pre,),
    )
    (target,) = handler.targets(Hook(id="h", event=HookEvent.STOP, command=("x",)), make_ctx(FAKE, tmp_path))
    assert target.pre_edits == (pre,)


def test_notes_passed_to_entry_target(tmp_path: Path) -> None:
    handler = DeclarativeHooks(
        file=lambda ctx: tmp_path / "h.json",
        events={HookEvent.STOP: "stop"},
        entry=lambda hook, command, ctx: {"c": command},
        artifact_dir=lambda ctx: tmp_path,
        notes=lambda ctx: ("n",),
    )
    hook = Hook(id="h", event=HookEvent.STOP, command=("x",), artifacts={"*": Artifact(filename="a.py", content=b"")})
    artifact, entry = handler.targets(hook, make_ctx(FAKE, tmp_path))
    assert entry.operation is Operation.LIST_ADD
    assert entry.notes == ("n",)
    assert artifact.operation is Operation.WRITE_FILE
    assert artifact.notes == ()


def test_artifact_hook_path_and_content(tmp_path: Path) -> None:
    ctx = make_ctx(FAKE_TOML, tmp_path)
    hook = Hook(
        id="h", event=HookEvent.STOP, artifacts={"faketoml": Artifact(filename="plug.ts", content=b"export {}")}
    )
    (target,) = FAKE_TOML.hooks.targets(hook, ctx)
    assert target.location.path == tmp_path / "home" / ".faketoml" / "plugins" / "o-h.ts"
    assert target.value == b"export {}"


def test_artifact_hook_without_artifact_blocked(tmp_path: Path) -> None:
    ctx = make_ctx(FAKE_TOML, tmp_path)
    hook = Hook(id="h", event=HookEvent.STOP, command=("x",))
    assert not FAKE_TOML.hooks.supports(hook, ctx).ok
    with pytest.raises(Unsupported, match="FakeToml hooks need a plugin artifact"):
        FAKE_TOML.hooks.targets(hook, ctx)
