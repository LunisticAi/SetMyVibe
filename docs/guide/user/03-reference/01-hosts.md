# Supported agents

SetMyVibe has thirteen built-in agents, always in this order: `claude`, `codex`, `opencode`, `pi`, `cursor`, `copilot`, `antigravity`, `kiro`, `devin`, `cline`, `junie`, `amp`, `zed`. The generated table [Host matrix](https://github.com/LunisticAi/setmyvibe/blob/main/docs/reference/host-matrix.md) lists what each agent supports at the user and project scope, the skill folders of each agent, and the skill features that each agent can express. Run `setmyvibe hosts --matrix` to print it. The matrix ends with a `Verified` column.

The `Verified` column says how a test proves each kind of resource. `agent` means a test runs the real agent, and the agent loads the resource. `schema` means the file that SetMyVibe writes passes the official schema of the agent. `docs only` means the format comes from the agent documentation.

SetMyVibe finds the executable of an agent only in the absolute entries of `PATH`. It ignores relative and empty entries, it does not search the current folder on Windows, and with no `PATH` it finds no executable by name.

A skill folder can be a symbolic link too. When the skill folders of two agents are one folder through a link, for example `~/.claude/skills` linked to `~/.agents/skills`, SetMyVibe installs a skill there once, and the plan lists both agents for it. A link inside an installed skill, such as the `python` link of a `.venv`, is a change outside SetMyVibe like any other: `status` reports `drift`, and the plan has a conflict. The source folder of a skill must not hold a link.

An agent file can be a symbolic link, for example `~/.claude/CLAUDE.md` linked to a prompt repository. SetMyVibe writes the file that the link names and keeps the link; the plan notes `writes through the link`. That file can be outside the agent folders. When the files of two agents link to one file, the plan has one change for both agents, and the file gets one block. A link that names a missing file creates that file. A link loop or a link to a folder is blocked with its reason.

## Claude Code (`claude`)

User and `local` MCP servers go through `claude mcp add-json` and `claude mcp remove`, because Claude Code rewrites `~/.claude.json` while it runs. When the `claude` executable is missing and no `claude` process runs, SetMyVibe edits the file directly and says so in the plan. A `local` server then goes under `projects.<project>.mcpServers` in `.claude.json`, and a user server under `mcpServers`. Claude Code stores an empty `args` list for every stdio server in `.claude.json`, and SetMyVibe expects that form there. Project MCP servers go into `.mcp.json`. Other agents share that file, so its entries get no empty `args` list. Claude Code has no `cwd` key and cannot store a disabled server; both are blocked. The startup timeout is dropped with a note, because Claude Code uses `MCP_TIMEOUT`. `CLAUDE_CONFIG_DIR` moves the configuration root. Claude Code skills can express every feature of [Skill syntax](#skill-syntax); a name and a description are optional.

## Codex (`codex`)

MCP servers are tables `[mcp_servers.name]` in `config.toml`. SetMyVibe edits the file and never runs `codex mcp add`. Codex has no SSE transport and no disabled servers. An environment reference works only when the key equals the variable name. At project scope, Codex loads `.codex/` files only in trusted projects; the plan says so. `CODEX_HOME` moves the root. Codex skips a new or changed hook until you trust it in Codex; the plan says so. A manual-only skill gets `policy.allow_implicit_invocation: false` in `agents/openai.yaml`.

## OpenCode (`opencode`)

MCP servers go under `mcp.servers.name` in `opencode.json` or `opencode.jsonc`. When both files exist in one folder, every OpenCode change in that folder is blocked until you keep one. Hooks are code plugins and need an `opencode` entry in `artifacts`. `XDG_CONFIG_HOME` moves the root. A manual-only skill gets `disable-model-invocation: true`.

## Pi (`pi`)

MCP servers go into `mcp.json`. Pi rejects SSE. `host_options` can carry keys such as `exposure`. Hooks are extensions and need a `pi` entry in `artifacts`. `PI_CODING_AGENT_DIR` moves the root. Project files need a trusted project. A manual-only skill gets `disable-model-invocation: true`.

## Cursor (`cursor`)

MCP servers go into `mcp.json` without a `type` key. Hooks go into `hooks.json`; SetMyVibe adds `"version": 1` when the file has none and leaves it in place on removal. Cursor user rules live in the Cursor settings, so user-scope instructions are blocked. Skills can be manual-only (`disable-model-invocation`) and limited to files (`paths`).

## GitHub Copilot in VS Code (`copilot`)

MCP servers go into `mcp-config.json` (user) and the project `.mcp.json`. `cwd` and SSE work only at user scope. An environment reference is replaced by the value of the variable at user scope and blocked when the variable is unset; in a project file it is always blocked. Hooks are blocked until the Copilot hook events are confirmed. User instructions go into `copilot-instructions.md` in the root, which Copilot CLI and the VS Code Copilot harness read; project instructions go into `AGENTS.md`. `COPILOT_HOME` moves the root. Skills can use `disable-model-invocation`, `user-invocable`, `context: fork`, and `argument-hint`.

## Antigravity (`antigravity`)

MCP servers go into `~/.gemini/config/mcp_config.json` (user) and `.agents/mcp_config.json` (project) under `mcpServers`. Remote servers use the key `serverUrl`. Antigravity supports only Streamable HTTP, so SSE is blocked. Antigravity documents no environment-variable syntax. An environment reference is replaced by the value of the variable at user scope and blocked when the variable is unset; in a project file it is always blocked. Hooks go into `hooks.json`, one key per hook; a matcher on `SessionStart` or `Stop` is blocked, because Antigravity ignores it. Skills go into `~/.gemini/config/skills` and `.agents/skills`; Antigravity also reads `~/.agents/skills` at user scope. Its `read_file` cannot cross symbolic links, so SetMyVibe installs these skills as copies. Restart Antigravity or start a new `agy` session.

## Kiro (`kiro`)

MCP servers go into `~/.kiro/settings/mcp.json` and `.kiro/settings/mcp.json`. `cwd` and SSE are blocked. An environment reference is written as `${NAME}`; Kiro expands it only for variables listed in its Mcp Approved Env Vars setting, and the plan says so. Hooks are blocked: Kiro documents no JSON trigger name for most hook events. User instructions go into `~/.kiro/steering/AGENTS.md`. In the Kiro CLI, trust the folder when it asks. The Kiro CLI expands `$ARGUMENTS` in a skill body.

## Devin (`devin`)

The Devin documentation is at docs.devin.ai. The root is `~/.config/devin` (Windows: `%APPDATA%\devin`). MCP servers go into `mcp_config.json` in the root and `.devin/mcp_config.json` in the project. Remote servers carry a `transport` key (`http` or `sse`). `cwd` is blocked. An environment reference is replaced by the value of the variable at user scope and blocked when the variable is unset; in a project file it is always blocked. Hooks go into `.devin/hooks.v1.json` at project scope and into `config.json` under `"hooks"` in the Devin root at user scope. User instructions are blocked until their path is confirmed. Reload Devin Desktop or start a new `devin` session. Skills go into `~/.agents/skills` and `.agents/skills`. Devin also reads the skills of `~/.config/devin`, `~/.codeium/windsurf`, `~/.claude`, `~/.copilot`, `~/.kiro`, `~/.cursor`, and `~/.codex` (each with `/skills`), and of `.devin`, `.windsurf`, `.claude`, `.github`, `.kiro`, `.cursor`, and `.codex` in the project, so a skill in these folders is also converted for Devin. Skills use `triggers` for manual-only and user-hidden, `subagent` for a forked context, `argument-hint`, and `allowed-tools`.

## Cline CLI (`cline`)

MCP servers go into `~/.cline/data/settings/cline_mcp_settings.json`. Project MCP servers are blocked, because Cline has no project MCP file. Remote servers carry a `type` key (`streamableHttp` or `sse`). `cwd` is blocked. An environment reference is replaced by the value of the variable at user scope and blocked when the variable is unset; in a project file it is always blocked. Hooks are blocked: Cline keeps one executable file per event, so two owners cannot share an event. User instructions go into `~/.agents/AGENTS.md`. Start a new `cline` session.

## Junie (`junie`)

MCP servers go into `~/.junie/mcp/mcp.json` and `.junie/mcp/mcp.json`. `cwd`, disabled servers, and SSE are blocked. An environment reference is replaced by the value of the variable at user scope and blocked when the variable is unset; in a project file it is always blocked. Hooks go into `~/.junie/config.json` at user scope; Junie ignores project hooks by default, so project hooks are blocked. Project skills go into `.junie/skills`. Start a new Junie session.

## Amp (`amp`)

MCP servers go under `amp.mcpServers` in `settings.json` or `settings.jsonc` of `~/.config/amp` and `.amp`. When both files exist in one folder, every Amp change in that folder is blocked until you keep one. `cwd`, disabled servers, and SSE are blocked. An environment reference is written as `${NAME}`. Hooks are plugins and need an `amp` entry in `artifacts`. After a project change, run `amp mcp approve <name>` for each new project MCP server.

## Zed (`zed`)

MCP servers are `context_servers` in `settings.json` of the Zed folder (`~/.config/zed`, or `XDG_CONFIG_HOME/zed` on Linux; Windows: `%APPDATA%\Zed`). `XDG_CONFIG_HOME` moves the root. Project MCP servers are blocked. `cwd`, disabled servers, and SSE are blocked. An environment reference is replaced by the value of the variable at user scope and blocked when the variable is unset; in a project file it is always blocked. Zed has no agent hooks. Reload the Zed window. A manual-only skill gets `disable-model-invocation: true`.

## Skill syntax

A skill can use the syntax of any supported agent. SetMyVibe converts each placed copy for the agents that read its folder. It changes only the frontmatter of `SKILL.md` and the YAML sidecar files, never the Markdown body, and it never changes your source folder.

| Feature | Meaning | When an agent cannot express it |
| --- | --- | --- |
| `manual-only` | Only you start the skill, not the model. | The skill is blocked. |
| `user-hidden` | Only the model starts the skill. | Plan note. |
| `fork-context` | The skill runs in a separate context. | Plan note. |
| `argument-hint` | A hint for the arguments of the skill. | Plan note. |
| `pre-approved-tools` | Tools that the skill can use without a question. | Plan note. |
| `file-scope` | The files that the skill applies to. | Plan note. |
| `arguments` | `$ARGUMENTS` in the body. | Plan note. |
| `shell-commands` | Shell commands in the body that run before the model reads it. | Plan note. |
| `skill-dir` | `${CLAUDE_SKILL_DIR}` in the body. | Plan note. |

The placed `name` is always the skill id, and a different name in the source gives a plan note. A frontmatter key that SetMyVibe does not know stays as it is.

A neutral `SKILL.md` needs no conversion for any agent: its frontmatter holds only `name` (equal to the skill id: lowercase letters, digits, and hyphens, at most 64 characters) and `description`, and its body uses none of the body features above. Each agent section above names the keys that SetMyVibe writes for that agent. The converted bytes are part of the desired content of the copy, so the next plan keeps a converted copy.

SetMyVibe blocks the skill in a folder when an agent that it can configure on this machine reads the folder and cannot express `manual-only`, does not accept the skill id as a name, or needs a description that the skill does not have. An installed copy stays. For an agent that is not detected, the same problem is only a note. A skill cannot be both `manual-only` and `user-hidden`.

## Shared locations

Several agents read the same location: `~/.agents/skills`, `~/.claude/skills` (Claude Code, OpenCode, Cursor, and Devin), the project `AGENTS.md`, and the project `.mcp.json`. SetMyVibe writes such a location once, and the change lists every agent that relies on it. When two agents would need different content at one location, the later agent is blocked with the reason.

A skill change lists every agent that reads its folder and asks for the same skill, also when the plan selects only some agents. A plan for some agents installs each skill where the plan for all agents does, and it is blocked where that plan is blocked, so it never replaces the skill of an agent that it did not select. A remove for some agents removes a shared skill folder for all of its readers. The `Skill folders (user)` column of the host matrix shows the folder each agent installs skills into and the other folders it reads; `setmyvibe skill_folders` (and the `skill_folders` MCP tool) returns the agents of each folder.
