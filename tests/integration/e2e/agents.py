"""Readers that ask the real agents which MCP servers they loaded from the sandbox."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable, Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

import tomlkit

from setmyvibe.contracts import ResourceKind
from tests.integration.e2e.sandbox import Sandbox

# Captured at import, before the autouse fixture of tests/conftest.py removes the agents from PATH.
ORIGINAL_PATH = os.environ.get("PATH", "")
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
CHECK, CROSS, BAR = chr(0x2713), chr(0x2717), chr(0x2502)
OPENCODE_STATE = re.compile(rf"([{CHECK}{CROSS}])\s+(\S+)")


def live_path() -> str:
    """SETMYVIBE_E2E_PATH (optional extra folders) followed by the PATH of the test run."""
    extra = os.environ.get("SETMYVIBE_E2E_PATH", "")
    return os.pathsep.join(p for p in (extra, ORIGINAL_PATH) if p)


def _first_json(text: str) -> Any:
    start = min((i for i in (text.find("{"), text.find("[")) if i >= 0), default=-1)
    assert start >= 0, text
    value, _ = json.JSONDecoder().raw_decode(text[start:])
    return value


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _store_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


@dataclass(frozen=True)
class Seen:
    """One MCP server as the agent reports it."""

    name: str
    state: str  # connected, failed, pending, or listed (the command does not connect)
    where: str | None  # user, project, local, or None when the agent does not say
    detail: str = ""


class Agent:
    host_id: str
    executable: str
    connects: ClassVar[bool] = False
    scopes: tuple[str, ...] | None = None  # None: every scope; otherwise the scopes the read command covers

    def argv(self, box: Sandbox, *args: str) -> list[str]:
        found = shutil.which(self.executable, path=box.path)
        assert found is not None, self.executable
        return [found, *args]

    def trust(self, box: Sandbox) -> None:
        """Trust the sandbox project, so that the agent loads and checks its servers at every scope."""

    def read(self, box: Sandbox, names: Collection[str]) -> dict[str, Seen]:
        raise NotImplementedError


class ClaudeCode(Agent):
    host_id = "claude"
    executable = "claude"
    connects = True

    def trust(self, box: Sandbox) -> None:
        settings = box.home / ".claude" / "settings.json"
        data = _load_json(settings)
        data["enableAllProjectMcpServers"] = True
        _store_json(settings, data)
        # Claude Code checks no server, user scope included, in a folder whose trust dialog is not accepted.
        state = box.home / ".claude.json"
        document = _load_json(state)
        document.setdefault("projects", {}).setdefault(str(box.project), {})["hasTrustDialogAccepted"] = True
        _store_json(state, document)

    def read(self, box: Sandbox, names: Collection[str]) -> dict[str, Seen]:
        seen: dict[str, Seen] = {}
        for name in names:
            result = box.agent(self.argv(box, "mcp", "get", name))
            if result.returncode != 0:
                continue
            fields: dict[str, str] = {}
            for line in result.stdout.splitlines():
                key, sep, value = line.strip().partition(": ")
                if sep:
                    fields.setdefault(key, value)
            status = fields.get("Status", "")
            state = "connected" if "Connected" in status else "pending" if "Pending" in status else "failed"
            scope = fields.get("Scope", "")
            where = next((w for w in ("user", "project", "local") if scope.lower().startswith(w)), None)
            seen[name] = Seen(name, state, where, fields.get("Issue", status))
        return seen


class Codex(Agent):
    host_id = "codex"
    executable = "codex"

    def trust(self, box: Sandbox) -> None:
        config = box.home / ".codex" / "config.toml"
        document = tomlkit.parse(config.read_text(encoding="utf-8")) if config.exists() else tomlkit.document()
        projects = document.get("projects")
        if projects is None:
            projects = tomlkit.table(is_super_table=True)
            document["projects"] = projects
        entry = tomlkit.table()
        entry["trust_level"] = "trusted"
        projects[str(box.project)] = entry
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(tomlkit.dumps(document), encoding="utf-8")

    def read(self, box: Sandbox, names: Collection[str]) -> dict[str, Seen]:
        result = box.agent(self.argv(box, "mcp", "list", "--json"))
        assert result.returncode == 0, result.stderr
        return {s["name"]: Seen(s["name"], "listed", None) for s in _first_json(result.stdout) if s["name"] in names}


class OpenCode(Agent):
    host_id = "opencode"
    executable = "opencode"
    connects = True

    def read(self, box: Sandbox, names: Collection[str]) -> dict[str, Seen]:
        config = box.agent(self.argv(box, "debug", "config"))
        assert config.returncode == 0, ANSI.sub("", config.stdout + config.stderr)
        loaded = set(_first_json(config.stdout).get("mcp", {})) & set(names)
        listing = box.agent(self.argv(box, "mcp", "list"))
        lines = ANSI.sub("", listing.stdout + listing.stderr).splitlines()
        seen = {name: Seen(name, "listed", None) for name in loaded}
        for index, line in enumerate(lines):
            match = OPENCODE_STATE.search(line)
            if match is None or match.group(2) not in loaded:
                continue
            detail = lines[index + 1].strip(" " + BAR) if index + 1 < len(lines) else ""
            state = "connected" if match.group(1) == CHECK else "failed"
            seen[match.group(2)] = Seen(match.group(2), state, None, detail)
        return seen


class Pi(Agent):
    host_id = "pi"
    executable = "pi"
    connects = True

    def trust(self, box: Sandbox) -> None:
        trust = box.home / ".pi" / "agent" / "trust.json"
        data = _load_json(trust)
        data[str(box.project)] = True
        _store_json(trust, data)

    def read(self, box: Sandbox, names: Collection[str]) -> dict[str, Seen]:
        result = box.agent(self.argv(box, "mcp", "list", "--json"))
        payload = _first_json(result.stdout)
        assert not payload.get("errors"), payload["errors"]
        seen: dict[str, Seen] = {}
        for server in payload.get("servers", []):
            if server["name"] not in names:
                continue
            where = {"global": "user", "project": "project"}.get(server.get("scope", ""))
            state = "connected" if server.get("state") == "connected" else "failed"
            seen[server["name"]] = Seen(server["name"], state, where, server.get("error") or "")
        return seen


class Copilot(Agent):
    host_id = "copilot"
    executable = "copilot"

    def trust(self, box: Sandbox) -> None:
        config = box.home / ".copilot" / "config.json"
        data = _load_json(config)
        folders = data.setdefault("trustedFolders", [])
        folders.append(str(box.project))
        _store_json(config, data)

    def read(self, box: Sandbox, names: Collection[str]) -> dict[str, Seen]:
        result = box.agent(self.argv(box, "mcp", "list", "--json"))
        assert result.returncode == 0, result.stderr
        servers: dict[str, Any] = _first_json(result.stdout).get("mcpServers", {})
        return {
            name: Seen(name, "listed", {"user": "user", "workspace": "project"}.get(entry.get("source", "")))
            for name, entry in servers.items()
            if name in names
        }


class ListingAgent(Agent):
    """An agent whose listing command prints the server names; no richer state is parsed."""

    def __init__(
        self, host_id: str, executable: str, args: tuple[str, ...], scopes: tuple[str, ...] | None = None
    ) -> None:
        self.host_id = host_id
        self.executable = executable
        self._args = args
        self.scopes = scopes

    def read(self, box: Sandbox, names: Collection[str]) -> dict[str, Seen]:
        result = box.agent(self.argv(box, *self._args))
        text = ANSI.sub("", result.stdout + result.stderr)
        assert result.returncode == 0, text
        return {n: Seen(n, "listed", None) for n in names if re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", text)}


# No reader: kiro (its listing command needs a login), junie (no listing command), zed (no agent CLI).
AGENTS: dict[str, Agent] = {
    a.host_id: a
    for a in (
        ClaudeCode(),
        Codex(),
        OpenCode(),
        Pi(),
        Copilot(),
        ListingAgent("antigravity", "agy", ("mcp", "list"), scopes=("user",)),
        ListingAgent("cline", "cline", ("config", "mcp", "--json")),
        ListingAgent("cursor", "cursor-agent", ("mcp", "list")),
        ListingAgent("devin", "devin", ("mcp", "list")),
        ListingAgent("amp", "amp", ("mcp", "list")),
    )
}


@dataclass(frozen=True)
class SkillSeen:
    """One skill as the agent lists it."""

    name: str
    detail: str  # opencode: the skill folder root; devin: who can start the skill; copilot: empty


DEVIN_SKILL = re.compile(r"^\s*/(?:[\w-]+:)?([\w-]+)\s+(user, model|user|model)\s")


def _opencode_skills(text: str) -> list[SkillSeen]:
    return [SkillSeen(s["name"], Path(s["location"]).parent.parent.as_posix()) for s in _first_json(text)]


def _copilot_skills(text: str) -> list[SkillSeen]:
    seen: list[SkillSeen] = []
    lines = iter(text.splitlines())
    for line in lines:
        if line.strip() == "Personal skills:":
            for entry in lines:
                if not entry.startswith("  "):
                    break
                seen.append(SkillSeen(entry.strip().split(" - ", 1)[0], ""))
            break
    return seen


def _devin_skills(text: str) -> list[SkillSeen]:
    return [SkillSeen(m.group(1), m.group(2)) for m in map(DEVIN_SKILL.match, text.splitlines()) if m]


@dataclass(frozen=True)
class SkillReader:
    """A command that lists the skills an agent loaded, without a login."""

    host_id: str
    executable: str
    args: tuple[str, ...]
    parse: Callable[[str], list[SkillSeen]]

    def read(self, box: Sandbox) -> list[SkillSeen]:
        found = shutil.which(self.executable, path=box.path)
        assert found is not None, self.executable
        result = box.agent([found, *self.args])
        text = ANSI.sub("", result.stdout + result.stderr)
        assert result.returncode == 0, text
        return self.parse(text)


# Checked in the e2e image: these commands list skills without a login. `amp skill list` waits for the network.
SKILL_READERS: dict[str, SkillReader] = {
    r.host_id: r
    for r in (
        SkillReader("opencode", "opencode", ("debug", "skill"), _opencode_skills),
        SkillReader("copilot", "copilot", ("skill", "list"), _copilot_skills),
        SkillReader("devin", "devin", ("skills", "list"), _devin_skills),
    )
}


@dataclass(frozen=True)
class Probe:
    """A command that makes an agent load the applied config with no model call and no login."""

    kinds: frozenset[ResourceKind]  # empty: a startup check only
    argv: tuple[str, ...]
    scopes: tuple[str, ...]
    check: Callable[[Sandbox, subprocess.CompletedProcess[str]], None]
    timeout: int = 120
    env: tuple[tuple[str, str], ...] = ()  # extra variables for the agent process


def _marks(box: Sandbox, event: str) -> list[dict[str, Any]]:
    """The payloads that the sandbox hook script recorded for one event."""
    log = box.marks / f"{event}.log"
    if not log.exists():
        return []
    payloads: list[dict[str, Any]] = []
    for line in log.read_text(encoding="utf-8").splitlines():
        raw = json.loads(line)["payload"]
        payloads.append(json.loads(raw) if raw else {})
    return payloads


def _text(result: subprocess.CompletedProcess[str]) -> str:
    return ANSI.sub("", result.stdout + result.stderr)


def _claude_hooks_ran(box: Sandbox, result: subprocess.CompletedProcess[str]) -> None:
    # Claude Code exits 1 here: it is not logged in. It runs its hooks before that.
    assert any(p.get("hook_event_name") == "SessionStart" for p in _marks(box, "session_start")), _text(result)
    prompts = _marks(box, "user_prompt_submit")
    assert any(p.get("hook_event_name") == "UserPromptSubmit" and p.get("prompt") == "hello" for p in prompts), prompts


def _codex_hook_ran(box: Sandbox, result: subprocess.CompletedProcess[str]) -> None:
    prompts = _marks(box, "user_prompt_submit")
    assert any(p.get("hook_event_name") == "UserPromptSubmit" for p in prompts), (prompts, _text(result))


def _codex_prompt_has_rules_and_skill(box: Sandbox, result: subprocess.CompletedProcess[str]) -> None:
    text = _text(result)
    assert result.returncode == 0, text
    assert "Use setmyvibe in this project." in text, text
    assert "smv-skill" in text, text


def _codex_doctor_clean(box: Sandbox, result: subprocess.CompletedProcess[str]) -> None:
    report = _first_json(result.stdout)
    failed = [c["id"] for c in report["checks"].values() if c["status"] == "fail"]
    assert set(failed) <= {"auth.credentials"}, failed


def _marker_logged(name: str) -> Callable[[Sandbox, subprocess.CompletedProcess[str]], None]:
    def check(box: Sandbox, result: subprocess.CompletedProcess[str]) -> None:
        assert result.returncode == 0, _text(result)
        log = box.marks / name
        assert log.exists() and "loaded" in log.read_text(encoding="utf-8"), _text(result)

    return check


def _copilot_lists_agents_md(box: Sandbox, result: subprocess.CompletedProcess[str]) -> None:
    assert result.returncode == 0, _text(result)
    assert "AGENTS.md" in _text(result), _text(result)


def _devin_lists_agents_md(box: Sandbox, result: subprocess.CompletedProcess[str]) -> None:
    assert result.returncode == 0, _text(result)
    assert str(box.project / "AGENTS.md") in _text(result), _text(result)


def _devin_doctor_ok(box: Sandbox, result: subprocess.CompletedProcess[str]) -> None:
    assert _first_json(result.stdout)["ok"] is True, _text(result)


_HOOK, _INSTRUCTIONS, _SKILL = ResourceKind.HOOK, ResourceKind.INSTRUCTIONS, ResourceKind.SKILL
_BOTH = ("user", "project")

# Checked in the e2e image: none of these commands calls a model or needs a login.
LOAD_CHECKS: dict[str, tuple[Probe, ...]] = {
    "claude": (Probe(frozenset({_HOOK}), ("claude", "-p", "hello"), ("user", "project", "local"), _claude_hooks_ran),),
    "codex": (
        Probe(
            frozenset({_HOOK}),
            ("codex", "exec", "--skip-git-repo-check", "--dangerously-bypass-hook-trust", "hello"),
            _BOTH,
            _codex_hook_ran,
            env=(("CODEX_API_KEY", "smv-e2e-key"), ("OPENAI_BASE_URL", "http://127.0.0.1:9")),
        ),
        Probe(
            frozenset({_INSTRUCTIONS, _SKILL}),
            ("codex", "debug", "prompt-input", "hello"),
            _BOTH,
            _codex_prompt_has_rules_and_skill,
        ),
        Probe(frozenset(), ("codex", "doctor", "--json"), _BOTH, _codex_doctor_clean),
    ),
    "opencode": (
        Probe(frozenset({_HOOK}), ("opencode", "debug", "config"), _BOTH, _marker_logged("opencode-plugin.log")),
    ),
    "pi": (Probe(frozenset({_HOOK}), ("pi", "--list-models"), _BOTH, _marker_logged("pi-extension.log")),),
    "copilot": (
        Probe(frozenset({_INSTRUCTIONS}), ("copilot", "instruction", "list"), ("project",), _copilot_lists_agents_md),
    ),
    "devin": (
        Probe(frozenset({_INSTRUCTIONS}), ("devin", "rules", "list"), ("project",), _devin_lists_agents_md),
        Probe(
            frozenset(),
            ("devin", "doctor", "--json", "--process-model", "in-process"),
            _BOTH,
            _devin_doctor_ok,
        ),
    ),
}
