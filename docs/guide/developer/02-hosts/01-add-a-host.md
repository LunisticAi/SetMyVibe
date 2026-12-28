# Add a host

A host is a `Host` record in a module of `src/setmyvibe/shared/engine/hosts/` (or in a third-party package). The record names the host, finds its root and executable, and holds one handler per resource kind. Handlers are shared classes that you configure with small functions.

## The record

`Host` fields: `id` (lowercase letters, digits, hyphens), `display_name`, `variants`, `root_override`, `root(env)`, `detect`, `files(ctx)` (file aliases for raw settings), the five handlers `mcp`, `skills`, `hooks`, `instructions`, `settings`, `write_roots(ctx)`, `next_steps(ctx)`, `fixtures_version`, and `verified`. `verified` maps each resource kind to a `Verification` level: `agent` (a live probe in `LOAD_CHECKS` or `AGENTS` loads it), `schema` (a target in `tests/conformance/schemas.py` validates the written file), or `docs` (the default). `test_declared_verification_matches_checks` in `tests/integration/e2e/test_agent_load.py` requires a check for each declared level.

Shared handlers: `McpInFile` and `McpViaCli` (MCP), `SkillFolders`, `DeclarativeHooks` and `ArtifactHooks`, `MarkdownInstructions`, `TypedSettings`, and `UnsupportedHandler` for a kind that the host cannot express. Pass `allows_symlinks=False` to `SkillFolders` when the agent cannot read a skill through a symbolic link: the planner then installs the skill as a copy for every configurable or selected reader of the folder. An agent without an environment-variable syntax calls `hosts.encoding.resolve_literal_values` in `encode` for `env` and `headers`: it inlines a set variable at user scope and blocks otherwise. A handler returns `Target` values and raises `Unsupported(reason)` to block a resource. A handler never reads or writes a file.

`McpViaCli` registers a server through the agent CLI and then reads the entry back from the agent file. Its `encode` must return the entry in the exact form that the CLI stores, with every default that the CLI adds: verification, drift, and rollback compare the stored JSON with that value. For example, `claude mcp add-json` stores `"args": []` for a stdio server without arguments, so the Claude Code host writes that key in `.claude.json` entries. Record the stored form in the host fixtures, and teach the fake CLI in `tests/conftest.py` the same default.

## Skill syntax

`SkillFolders(write, reads, syntax=...)` also says how the agent reads a skill. `syntax` is a `SkillSyntax` from `setmyvibe.shared.engine.skill_syntax`; the default, `STANDARD_SYNTAX`, is the agentskills.io standard. The planner converts each placed skill with these descriptions. A description holds:

- `spellings`: one `Spelling` for each feature that the agent can express. It names the feature, the place (`FrontmatterKey` in `SKILL.md`, or `SidecarKey` in a YAML file of the skill folder), and, for a flag, the value that means "on".
- `body_tokens`: the body tokens that the agent expands.
- `name_pattern`: the names that the agent accepts; `None` accepts every skill id.
- `requires_description` and `description_max`.

Shared spellings such as `DISABLE_MODEL_INVOCATION` and `ALLOWED_TOOLS` are in the same module. An agent with its own spelling defines it in its host module:

```python
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders
from setmyvibe.shared.engine.skill_syntax import SidecarKey, SkillFeature, SkillSyntax, Spelling

CODEX_MANUAL_ONLY = Spelling(
    SkillFeature.MANUAL_ONLY, SidecarKey("agents/openai.yaml", ("policy", "allow_implicit_invocation")), False
)
SKILL_SYNTAX = SkillSyntax(spellings=(CODEX_MANUAL_ONLY,))
skills = SkillFolders(write, reads, syntax=SKILL_SYNTAX)
```

## Register the host

Built-in hosts are listed in `BUILTIN_HOSTS` in `engine/hosts/registry.py`, in the fixed order of the docs. A third-party package exposes a `Host` object through the `setmyvibe.hosts` entry point group. A duplicate id is an error.

Checklist for a new host.

1. Write the record from the documentation of the host and note the source URLs in the module.
2. Write hand-made fixtures in `tests/fixtures/<host>/<version>/user` and `project`, with comments, odd indentation, and CRLF. Never copy files from a real home folder.
3. Add `tests/integration/contract/test_<host>_contract.py` with a subclass of `HostContract`.
4. Add unit tests for every encoder rule: reference syntax, dropped fields, and blocked reasons.
5. Add the host to `BUILTIN_HOSTS`, regenerate `docs/reference/host-matrix.md` with `setmyvibe hosts --matrix`, and run the docs test.
6. Run the contract on Linux, macOS, and Windows through CI.
7. Add the agent install line to `tests/integration/e2e/docker/Dockerfile`, check its listing command without a login, and add a reader in `tests/integration/e2e/agents.py` only when the command works. Declare `verified` for each kind that one of these checks covers.
8. Describe the skill syntax from the skill documentation of the agent; a field that the documentation does not state keeps the standard value. Add the host to the tables in `tests/unit/shared/engine/hosts/test_skill_syntaxes.py`.

## The contract

`tests.fakes.home.HostContract` proves the laws for one host: every fixture round-trips through its codec, applying twice is stable at every scope, removing restores the bytes, decoding inverts encoding, and every blocked reason is a clean sentence. Subclass it, set `host`, `fixtures`, and optionally `typed_settings`:

```python
from pathlib import Path

from tests.fakes.home import HostContract

from my_package import MY_HOST

class TestMyHostContract(HostContract):
    host = MY_HOST
    fixtures = Path(__file__).parent / "fixtures" / "1.0"
```
