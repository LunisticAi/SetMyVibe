from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import Artifact, Hook, HookEvent, JsonValue, Operation, Selector
from setmyvibe.shared.engine.hosts.base import HostContext, Unsupported
from setmyvibe.shared.engine.hosts.handlers.hooks import DeclarativeHooks, NamedHooks
from tests.fakes.ctx import make_ctx
from tests.fakes.host import FAKE

_EVENTS = {HookEvent.PRE_TOOL_USE: "PreToolUse"}


def _entry(hook: Hook, command: str, ctx: HostContext) -> JsonValue:
    return {"command": command}


def _declarative(root: Selector = ("hooks",)) -> DeclarativeHooks:
    return DeclarativeHooks(
        file=lambda ctx: ctx.root / "h.json",
        events=_EVENTS,
        entry=_entry,
        artifact_dir=lambda ctx: ctx.root / "art",
        root=root,
    )


def _named() -> NamedHooks:
    return NamedHooks(
        file=lambda ctx: ctx.root / "h.json",
        events=_EVENTS,
        entry=_entry,
        artifact_dir=lambda ctx: ctx.root / "art",
    )


def _hook(**extra: object) -> Hook:
    return Hook(id="h", event=HookEvent.PRE_TOOL_USE, command=("x",), **extra)  # type: ignore[arg-type]


def test_declarative_root_empty_puts_event_at_top_level(tmp_path: Path) -> None:
    (target,) = _declarative(root=()).targets(_hook(), make_ctx(FAKE, tmp_path))
    assert target.location.selector == ("PreToolUse",)


def test_declarative_default_root_is_hooks(tmp_path: Path) -> None:
    (target,) = _declarative().targets(_hook(), make_ctx(FAKE, tmp_path))
    assert target.location.selector == ("hooks", "PreToolUse")


def test_named_hooks_one_key_per_owner_and_id(tmp_path: Path) -> None:
    (target,) = _named().targets(_hook(), make_ctx(FAKE, tmp_path))
    assert target.location.selector == ("o-h",)
    assert target.operation is Operation.SET
    assert target.value == {"PreToolUse": [{"command": "x"}]}


def test_named_hooks_artifact_written_and_substituted(tmp_path: Path) -> None:
    hook = Hook(
        id="h",
        event=HookEvent.PRE_TOOL_USE,
        command=("python", "{artifact}"),
        artifacts={"*": Artifact(filename="a.py", content=b"x")},
    )
    ctx = make_ctx(FAKE, tmp_path)
    written, hook_target = _named().targets(hook, ctx)
    assert written.operation is Operation.WRITE_FILE
    assert written.location.path == ctx.root / "art" / "o" / "a.py"
    assert hook_target.shell_command is not None
    assert str(written.location.path) in hook_target.shell_command


def test_named_hooks_unknown_event_blocked(tmp_path: Path) -> None:
    ctx = make_ctx(FAKE, tmp_path)
    hook = Hook(id="n", event=HookEvent.NOTIFICATION, command=("x",))
    assert _named().supports(hook, ctx).ok is False
    with pytest.raises(Unsupported, match="has no notification hook event"):
        _named().targets(hook, ctx)
