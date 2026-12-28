from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import Instructions, InstructionsMode, Operation, Position, Scope, ScopeKind
from setmyvibe.shared.engine.hosts.base import Unsupported
from tests.fakes.ctx import make_ctx
from tests.fakes.host import FAKE, FAKE_TOML


def test_block_target(tmp_path: Path) -> None:
    ctx = make_ctx(FAKE, tmp_path, owner="memorykit")
    instr = Instructions(id="policy", content="Be kind.", position=Position.START)
    (target,) = FAKE.instructions.targets(instr, ctx)
    assert target.operation is Operation.BLOCK_SET
    assert target.location.selector == ("block", "memorykit/policy")
    assert target.value == "Be kind." and target.position is Position.START
    assert target.location.path == tmp_path / "home" / ".fake" / "RULES.md"


def test_file_target(tmp_path: Path) -> None:
    ctx = make_ctx(FAKE, tmp_path)
    instr = Instructions(id="policy", content="Body", mode=InstructionsMode.FILE)
    (target,) = FAKE.instructions.targets(instr, ctx)
    assert target.operation is Operation.WRITE_FILE and target.value == b"Body"


def test_unsupported_file(tmp_path: Path) -> None:
    ctx = make_ctx(FAKE_TOML, tmp_path)
    instr = Instructions(id="policy", content="x")
    assert not FAKE_TOML.instructions.supports(instr, ctx).ok
    with pytest.raises(Unsupported, match="no user rules file"):
        FAKE_TOML.instructions.targets(instr, ctx)
    project = Scope(kind=ScopeKind.PROJECT, project=tmp_path / "proj")
    (target,) = FAKE_TOML.instructions.targets(instr, make_ctx(FAKE_TOML, tmp_path, scope=project))
    assert target.location.path == tmp_path / "proj" / "RULES.md"
