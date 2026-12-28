"""A throwaway home and project in which the real setmyvibe CLI and the real agents run."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import jsonschema

from setmyvibe.contracts import McpServer, Vibe
from setmyvibe.shared.engine.codecs import codec_for
from setmyvibe.shared.engine.codecs.markdown import MarkdownDocument
from setmyvibe.shared.engine.envelope import load_schema
from setmyvibe.shared.engine.hashing import Missing
from setmyvibe.shared.engine.hosts.base import Host
from setmyvibe.shared.engine.vibe_file import parse_vibe_file
from tests.fakes.home import system_variables

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
STDIO_SERVER = Path(__file__).with_name("mcp_stdio_server.py")
OWNER = "smv-e2e"
TOKEN = "smv-e2e-token"
# Agents without environment-variable syntax store the value of each reference (user scope only).
INLINING_HOSTS = frozenset({"antigravity", "cline", "copilot", "devin", "junie", "zed"})
HTTP_HEADER = "X-Smv-Token"
CLI = "import sys; from setmyvibe import application; sys.exit(application().cli.main(sys.argv[1:]))"
_PASSED_THROUGH = ("SYSTEMROOT", "COMSPEC", "PATHEXT", "TEMP", "TMP", "TMPDIR", "WINDIR")


MARKER_SCRIPT = (
    "import json, os, sys\n"
    "folder = os.environ.get('SMV_MARKER_DIR')\n"
    "if folder:\n"
    "    data = '' if sys.stdin.isatty() else sys.stdin.read()\n"
    "    with open(os.path.join(folder, sys.argv[1] + '.log'), 'a', encoding='utf-8') as out:\n"
    "        out.write(json.dumps({'event': sys.argv[1], 'payload': data}) + '\\n')\n"
)
OPENCODE_PLUGIN = (
    'import { appendFileSync } from "node:fs";\n'
    'import { join } from "node:path";\n'
    "export const SmvPlugin = async () => {\n"
    '  if (process.env.SMV_MARKER_DIR) appendFileSync(join(process.env.SMV_MARKER_DIR, "opencode-plugin.log"), "loaded\\n");\n'
    "  return {};\n"
    "};\n"
)
PI_EXTENSION = (
    'import { appendFileSync } from "node:fs";\n'
    'import { join } from "node:path";\n'
    "export default function (pi: unknown): void {\n"
    '  if (process.env.SMV_MARKER_DIR) appendFileSync(join(process.env.SMV_MARKER_DIR, "pi-extension.log"), "loaded\\n");\n'
    "}\n"
)
AMP_PLUGIN = PI_EXTENSION.replace("pi-extension.log", "amp-plugin.log").replace("pi: unknown", "amp: unknown")


def scope_args(scope: str, project: Path) -> list[str]:
    if scope == "user":
        return ["--scope", "user"]
    return ["--scope", scope, "--project", str(project)]


def _toml(value: str) -> str:
    return json.dumps(value)


@dataclass(frozen=True)
class VibeSpec:
    """The resources of the series. One vibe file, the same for every host."""

    http_url: str
    plain_args: tuple[str, ...] = ()

    def render(self, skill_source: Path, bare_server: Path) -> str:
        python = _toml(sys.executable)
        server = _toml(str(STDIO_SERVER))
        plain = ", ".join(_toml(a) for a in (str(STDIO_SERVER), *self.plain_args))
        return "\n".join(
            [
                f'owner = "{OWNER}"',
                "",
                "[[mcp]]",
                'name = "smv-stdio"',
                f"command = {python}",
                f"args = [{server}, {_toml('TOKEN=' + TOKEN)}, {_toml('LEVEL=info')}]",
                'env = { TOKEN = { env = "TOKEN" }, LEVEL = "info" }',
                "",
                "[[mcp]]",
                'name = "smv-plain"',
                f"command = {python}",
                f"args = [{plain}]",
                "",
                "[[mcp]]",
                'name = "smv-bare"',
                f"command = {_toml(str(bare_server))}",
                "",
                "[[mcp]]",
                'name = "smv-http"',
                f"url = {_toml(self.http_url)}",
                f'headers = {{ {HTTP_HEADER} = {{ env = "SMV_HTTP_TOKEN" }} }}',
                "",
                "[[skill]]",
                'id = "smv-skill"',
                f"source = {_toml(str(skill_source))}",
                "",
                "[[instructions]]",
                'id = "smv-rules"',
                'content = "Use setmyvibe in this project."',
                "",
                "[[hook]]",
                'id = "smv-start"',
                'event = "session_start"',
                f'command = [{python}, "{{artifact}}", "session_start"]',
                'artifact = { filename = "smv_hook.py", path = "hooks/smv_hook.py" }',
                "",
                "[[hook]]",
                'id = "smv-hook"',
                'event = "user_prompt_submit"',
                f'command = [{python}, "{{artifact}}", "user_prompt_submit"]',
                'artifact = { filename = "smv_hook.py", path = "hooks/smv_hook.py" }',
                "",
                "[[hook]]",
                'id = "smv-plugin"',
                'event = "session_start"',
                'hosts = ["opencode", "pi", "amp"]',
                "artifacts = { "
                'opencode = { filename = "smv_plugin.js", path = "hooks/smv_plugin.js" }, '
                'pi = { filename = "smv_extension.ts", path = "hooks/smv_extension.ts" }, '
                'amp = { filename = "smv_amp.ts", path = "hooks/smv_amp.ts" } }',
                "",
                "[[setting]]",
                'key = "claude.permissions.allow"',
                'value = ["Bash(ls:*)"]',
                'hosts = ["claude"]',
                "",
                "[[setting]]",
                'key = "opencode.instructions"',
                'value = ["smv-extra.md"]',
                'hosts = ["opencode"]',
                "",
            ]
        )


def _bare_launcher(folder: Path) -> Path:
    """An executable that starts the stdio server with no arguments."""
    if os.name == "nt":
        path = folder / "smv-bare.cmd"
        path.write_text(f'@"{sys.executable}" "{STDIO_SERVER}"\r\n', encoding="utf-8")
        return path
    path = folder / "smv-bare"
    path.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{STDIO_SERVER}"\n', encoding="utf-8")
    path.chmod(0o755)
    return path


class Sandbox:
    """A home folder, a project folder, and a state folder under one temporary root."""

    def __init__(self, root: Path, path: str) -> None:
        self.root = root
        self.home = root / "home"
        self.project = root / "project"
        self.vibe_dir = root / "vibe"
        for folder in (self.home, self.project, self.vibe_dir):
            folder.mkdir(parents=True, exist_ok=True)
        self.project = self.project.resolve()
        self.path = path
        self.skill_source = self.vibe_dir / "skills" / "smv-skill"
        self.skill_source.mkdir(parents=True, exist_ok=True)
        (self.skill_source / "SKILL.md").write_text(
            "---\nname: smv-skill\ndescription: setmyvibe end-to-end sample\n---\nSay smv.\n", encoding="utf-8"
        )
        hooks = self.vibe_dir / "hooks"
        hooks.mkdir(exist_ok=True)
        (hooks / "smv_hook.py").write_text(MARKER_SCRIPT, encoding="utf-8")
        (hooks / "smv_plugin.js").write_text(OPENCODE_PLUGIN, encoding="utf-8")
        (hooks / "smv_extension.ts").write_text(PI_EXTENSION, encoding="utf-8")
        (hooks / "smv_amp.ts").write_text(AMP_PLUGIN, encoding="utf-8")
        self.marks = root / "marks"
        self.marks.mkdir(parents=True, exist_ok=True)
        self.vibe_path = self.vibe_dir / "setmyvibe.toml"
        self.bare_server = _bare_launcher(self.vibe_dir)

    def env(self, extra: Mapping[str, str] | None = None) -> dict[str, str]:
        env = {
            "PATH": self.path,
            "HOME": str(self.home),
            "USERPROFILE": str(self.home),
            "APPDATA": str(self.home / "AppData" / "Roaming"),
            "LOCALAPPDATA": str(self.home / "AppData" / "Local"),
            "SETMYVIBE_STATE_DIR": str(self.root / "state"),
            "SETMYVIBE_CONFIG_DIR": str(self.root / "config"),
            "SETMYVIBE_DATA_DIR": str(self.root / "data"),
            "SETMYVIBE_LOCK_TIMEOUT": "10",
            "SETMYVIBE_FAKE_CLI_LOG": str(self.root / "fake-cli.log"),
            "TOKEN": TOKEN,
            "SMV_HTTP_TOKEN": TOKEN,
            # mirror turns the literal LEVEL of smv-stdio into an environment reference; the agent resolves it here.
            "LEVEL": "info",
            "SMV_MARKER_DIR": str(self.marks),
            "NO_COLOR": "1",
            "TERM": "dumb",
            "LANG": "C.UTF-8",
        }
        env.update(system_variables())
        env.update(extra or {})
        return env

    def seed(self, host: Host) -> None:
        fixtures = FIXTURES / host.id / host.fixtures_version
        if (fixtures / "user").is_dir():
            shutil.copytree(fixtures / "user", self.home, dirs_exist_ok=True)
        if (fixtures / "project").is_dir():
            shutil.copytree(fixtures / "project", self.project, dirs_exist_ok=True)

    def write_vibe(self, spec: VibeSpec) -> Vibe:
        text = spec.render(self.skill_source, self.bare_server)
        self.vibe_path.write_text(text, encoding="utf-8")
        return parse_vibe_file(text, base=self.vibe_dir, home=self.home, read=lambda p: p.read_bytes())

    def run(self, *args: str, extra_env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-c", CLI, *args],
            cwd=self.project,
            env=self.env(extra_env),
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )

    def json(self, *args: str, extra_env: Mapping[str, str] | None = None) -> dict[str, Any]:
        result = self.run(*args, extra_env=extra_env)
        assert result.returncode == 0, (args, result.returncode, result.stdout, result.stderr)
        payload: dict[str, Any] = json.loads(result.stdout)
        jsonschema.validate(payload, load_schema())
        return payload

    def write(self, command: str, *args: str, extra_env: Mapping[str, str] | None = None) -> dict[str, Any]:
        """Preview a mutating command, then run it with the plan digest of the preview."""
        digest = self.json(command, *args, extra_env=extra_env)["plan_digest"]
        return self.json(command, *args, "--expect", digest, extra_env=extra_env)

    def agent(
        self, argv: list[str], timeout: int = 180, extra_env: Mapping[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            argv,
            cwd=self.project,
            env=self.env(extra_env),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )

    def snapshot(self, paths: set[Path]) -> dict[str, object]:
        """The content of each path; a link or folder is compared by what it points to or holds."""
        result: dict[str, object] = {}
        for path in sorted(paths):
            if path.is_symlink():
                result[str(path)] = ("link", os.readlink(path))
            elif path.is_dir():
                result[str(path)] = ("dir", sorted(p.relative_to(path).as_posix() for p in path.rglob("*")))
            elif path.is_file():
                data = path.read_bytes()
                result[str(path)] = _claude_servers(json.loads(data)) if path.name == ".claude.json" else data
            elif path.name == ".claude.json":
                # The claude CLI creates the file on its first run: a missing file holds no MCP entries.
                result[str(path)] = _claude_servers({})
            else:
                result[str(path)] = None
        return result


def _claude_servers(data: dict[str, Any]) -> dict[str, Any]:
    """Claude Code rewrites its own keys in .claude.json; compare only the MCP entries."""
    projects = data.get("projects") or {}
    return {
        "mcpServers": data.get("mcpServers") or {},
        "projects": {k: v["mcpServers"] for k, v in projects.items() if isinstance(v, dict) and v.get("mcpServers")},
    }


def decoded_servers(host: Host, changes: list[dict[str, Any]]) -> dict[str, McpServer]:
    """Read every MCP entry of the changes back from disk and decode it with the host record."""
    found: dict[str, McpServer] = {}
    for change in changes:
        if change["kind"] != "mcp" or change["status"] == "blocked":
            continue
        location = change["location"]
        path = Path(location["path"])
        document = codec_for(path)(path.read_bytes())
        assert not isinstance(document, MarkdownDocument)
        raw = document.get(tuple(location["selector"]))
        name = change["resource_id"].split(":", 1)[1]
        assert not isinstance(raw, Missing), (host.id, name, path)
        server = host.mcp.decode(name, raw)
        assert isinstance(server, McpServer), (host.id, name, raw)
        found[name] = server
    return found
