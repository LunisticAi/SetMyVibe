from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from setmyvibe.contracts import Hook, Setting
from setmyvibe.shared.engine.vibe_file import parse_vibe_file
from tests.integration.e2e.sandbox import MARKER_SCRIPT, Sandbox, VibeSpec


def test_sandbox_vibe_parses_every_hook(tmp_path: Path) -> None:
    box = Sandbox(tmp_path / "box", "")
    vibe = box.write_vibe(VibeSpec(http_url="http://127.0.0.1:9/mcp"))
    hooks = [r for r in vibe.resources if isinstance(r, Hook)]
    assert [h.id for h in hooks] == ["smv-start", "smv-hook", "smv-plugin"]
    assert set(hooks[2].artifacts) == {"opencode", "pi", "amp"}
    assert len([r for r in vibe.resources if isinstance(r, Setting)]) == 2
    assert parse_vibe_file(
        box.vibe_path.read_text("utf-8"), base=box.vibe_dir, home=box.home, read=lambda p: p.read_bytes()
    )


def test_marker_script_records_event_and_payload(tmp_path: Path) -> None:
    script = tmp_path / "hook.py"
    script.write_text(MARKER_SCRIPT, encoding="utf-8")
    env = {"SMV_MARKER_DIR": str(tmp_path)}
    subprocess.run([sys.executable, str(script), "session_start"], input='{"a": 1}', env=env, text=True, check=True)
    line = (tmp_path / "session_start.log").read_text("utf-8").strip()
    assert json.loads(line) == {"event": "session_start", "payload": '{"a": 1}'}
