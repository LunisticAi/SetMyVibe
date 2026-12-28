"""The files that the mirror endpoint writes."""

from __future__ import annotations

import json
import stat
import sys
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from setmyvibe import application
from setmyvibe.shared.engine.envelope import load_schema
from tests.integration.surfaces import conftest as surfaces
from tests.integration.surfaces.cli import run_console_script

# The console script leaves a runtime behind; this fixture stops it.
runtime_root = surfaces.runtime_root


def _run(capsys: pytest.CaptureFixture[str], *args: str) -> dict[str, Any]:
    code = application().cli.main(list(args))  # pyright: ignore[reportAttributeAccessIssue]
    out = capsys.readouterr().out
    assert code == 0, out
    payload: dict[str, Any] = json.loads(out)
    jsonschema.validate(payload, load_schema())
    return payload


def _seed(args: list[str]) -> None:
    data = {"mcpServers": {"tok": {"type": "stdio", "command": "srv", "args": args}}}
    (Path.home() / ".claude.json").write_text(json.dumps(data))


def _mirror(capsys: pytest.CaptureFixture[str], *args: str) -> dict[str, Any]:
    return _run(capsys, "mirror", "--from", "claude", "--to", "codex", *args)


@pytest.mark.parametrize("write", ["vibe.toml", "~/vibe.toml"])
def test_write_resolves_from_the_side_of_the_caller(write: str, tmp_path: Path, runtime_root: Path) -> None:
    _seed([])
    caller = tmp_path / "caller"
    caller.mkdir()
    done = run_console_script(
        *("mirror", "--from", "claude", "--to", "codex", "--write", write),
        runtime_root=runtime_root,
        cwd=caller,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    expected = Path.home() / "vibe.toml" if write.startswith("~") else caller / "vibe.toml"
    assert Path(json.loads(done.stdout)["vibe_file"]) == expected and expected.is_file()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no such modes")
def test_the_vibe_file_is_private(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    _seed(["--token", "s3cr3t"])
    target = tmp_path / "vibe.toml"
    target.write_text("# mine\n")
    target.chmod(0o644)
    payload = _mirror(capsys, "--write", str(target))
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert len(payload["warnings"]) == 1
    assert target.read_text().startswith("# mine\n")
    fresh = tmp_path / "new.toml"
    _mirror(capsys, "--write", str(fresh))
    assert stat.S_IMODE(fresh.stat().st_mode) == 0o600


def test_mirror_keeps_the_tables_it_does_not_change(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    _seed([])
    target = tmp_path / "vibe.toml"
    written = (
        '# hooks\n[[hook]]\nid = "h"\nevent = "stop"\ncommand = ["python", "{artifact}"]\n'
        'artifact = { filename = "x.py", path = "x.py" }\n\n[[instructions]]\nid = "p"\ncontent_file = "p.md"\n'
    )
    (tmp_path / "x.py").write_text("print(1)\n")
    (tmp_path / "p.md").write_text("Be kind.\n")
    target.write_text(written)
    _mirror(capsys, "--write", str(target))
    assert target.read_text().startswith(written)
