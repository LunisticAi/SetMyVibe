from __future__ import annotations

import json
from pathlib import Path

import pytest

from setmyvibe.contracts import CliSpec, Setting
from setmyvibe.integrations.processes import Processes
from setmyvibe.shared.engine.hosts.claude import CLAUDE
from tests.conftest import FakeCli
from tests.fakes.home import HostContract
from tests.fakes.services import current_env

_URL = "https://example.invalid/mcp"

# What Claude Code 2.1.346 stores for each value given to `claude mcp add-json`, recorded in an
# empty home at user and local scope. Only a stdio server changes: an empty "args" list follows "command".
RECORDED: list[tuple[dict[str, object], dict[str, object]]] = [
    ({"type": "stdio", "command": "/bin/true"}, {"type": "stdio", "command": "/bin/true", "args": []}),
    (
        {"type": "stdio", "command": "/bin/true", "env": {"K": "V"}},
        {"type": "stdio", "command": "/bin/true", "args": [], "env": {"K": "V"}},
    ),
    (
        {"type": "stdio", "command": "/bin/true", "args": ["x"]},
        {"type": "stdio", "command": "/bin/true", "args": ["x"]},
    ),
    ({"command": "/bin/true"}, {"command": "/bin/true", "args": []}),
    ({"type": "http", "url": _URL}, {"type": "http", "url": _URL}),
    ({"type": "sse", "url": _URL}, {"type": "sse", "url": _URL}),
    ({"type": "http", "url": _URL, "headers": {"X": "1"}}, {"type": "http", "url": _URL, "headers": {"X": "1"}}),
]


class TestClaudeContract(HostContract):
    host = CLAUDE
    fixtures = Path(__file__).resolve().parents[2] / "fixtures" / "claude" / "2.1.346"
    typed_settings = (
        Setting(key="claude.permissions.allow", value=["Bash(smv-contract)"]),
        Setting(key="claude.env", value={"SMV": "1"}),
    )


@pytest.mark.parametrize("scope", ["user", "local"])
@pytest.mark.parametrize(("given", "stored"), RECORDED)
def test_fake_claude_stores_what_claude_code_stores(
    given: dict[str, object], stored: dict[str, object], scope: str, fake_cli: FakeCli, tmp_path: Path
) -> None:
    env = current_env()
    project = (tmp_path / "project").resolve()
    project.mkdir()
    Processes(env).run_cli(
        CliSpec(argv=("claude", "mcp", "add-json", "--scope", scope, "s", json.dumps(given)), cwd=project)
    )
    data = json.loads((env.home / ".claude.json").read_text(encoding="utf-8"))
    node = data if scope == "user" else data["projects"][project.as_posix()]
    assert list(node["mcpServers"]["s"].items()) == list(stored.items())
