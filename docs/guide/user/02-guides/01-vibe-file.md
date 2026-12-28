# The vibe file format

A vibe file is a TOML file that lists the resources one owner wants in the agents. The top-level key `owner` is optional and defaults to `user`. Unknown keys and values of a wrong type, such as a string for `args` or `enabled`, are errors: the message names the table and the key.

## Resource tables

Each resource kind has one array of tables.

| Table | Key fields | Meaning |
| --- | --- | --- |
| `[[mcp]]` | `name`, `command` and `args`, or `url`; `env`, `headers`, `cwd`, `transport`, `startup_timeout_seconds`, `enabled`, `host_options` | An MCP server. Give exactly one of `command` (stdio) or `url` (HTTP or SSE). |
| `[[skill]]` | `id`, `source`, `install_mode`, `sources` | A folder that holds `SKILL.md`. Without `install_mode`, a skill is a `copy` at project scope and a `symlink` at user and `local` scope. `symlink` copies the folder into the SetMyVibe skill store (`<user data folder>/setmyvibe/skills/<owner>/<id>/`, moved by `SETMYVIBE_DATA_DIR`) and links the agent folder to that copy. `copy` places a standalone copy in the agent folder. SetMyVibe uses `copy` by itself when an agent that reads the folder cannot follow symbolic links (Antigravity) or when the system cannot create them; the plan notes it, and an existing link moves to a copy at the next apply. A change to the source reaches the agents only after the next apply. A source that is missing, is inside the skill store, or holds a symbolic link blocks the skill, and the installed copy stays. `sources` overrides the folder for one host. The source can use the skill syntax of any supported agent (see [Supported agents](../03-reference/01-hosts.md)). Most agents need a `description`. The plan notes the features that an agent loses, and it blocks a skill that a detected agent cannot use. |
| `[[hook]]` | `id`, `event`, `command`, `matcher`, `timeout_seconds`, `artifact`, `artifacts` | A command that the agent runs on an event such as `user_prompt_submit`, `pre_tool_use`, `post_tool_use`, `stop`, `session_start`, `session_end`, or `notification`. |
| `[[instructions]]` | `id`, `content` or `content_file`, `mode`, `position` | Markdown that goes into the instruction file of the agent, as a marked block or as a whole file. |
| `[[setting]]` | `key`, `value` | A typed setting, for example `claude.permissions.allow`. |
| `[[raw_setting]]` | `host`, `file`, `selector`, `value`, `merge` | A value at a path of keys in a host file. The plan marks it as raw. |

Every table accepts `hosts = ["claude", "codex"]` to limit the resource to some agents. Without `hosts`, the resource goes to every selected agent.

## Paths

`source` of a skill and `content_file` of an instruction accept a path. A leading `~` is your home folder. A relative path resolves from the folder that holds the vibe file.

## Secrets: environment references

A value in `env` or `headers` is either a literal string or a reference written `{ env = "NAME" }`. The reference is translated into the syntax of each agent (for example `${NAME}` for Claude Code and Pi, `{env:NAME}` for OpenCode). In `env`, Codex accepts a reference only when the key equals the variable name; in `headers`, it accepts every name. Agents without a reference syntax (Antigravity, Cline, Copilot, Devin, Junie, Zed) get the value of the variable at user scope, and the plan notes it. These agents block the entry when the variable is unset, and always in a project file, so a secret never reaches a file that git can track. A blocked entry appears in the plan with its reason.

A literal that you write stays in the vibe file, and apply writes it into the agent files. The previews hide the literals that SetMyVibe recognizes (see [The command line, the MCP server, and the JSON contract](02-cli-and-json.md)).

## A hook that ships a script

A hook can carry a file. `artifact = { filename = "lint.py", path = "hooks/lint.py" }` reads `hooks/lint.py` next to the vibe file, places it inside the agent folder, and replaces `{artifact}` in `command` with the placed path:

```toml
[[hook]]
id = "lint"
event = "post_tool_use"
command = ["python", "{artifact}"]
artifact = { filename = "lint.py", path = "hooks/lint.py" }
```

OpenCode, Pi, and Amp load hooks as plugin files. `artifacts` gives one file for each host id, and SetMyVibe places each file in the plugin folder of that agent. A hook that has no `artifacts` entry for one of these agents is blocked for that agent, and the plan gives the reason. This hook runs a plugin on OpenCode and Pi:

```toml
[[hook]]
id = "audit"
event = "session_start"
hosts = ["opencode", "pi"]
artifacts = { opencode = { filename = "audit.js", path = "hooks/audit.js" }, pi = { filename = "audit.ts", path = "hooks/audit.ts" } }
```

`artifact` and `artifacts` can appear in the same hook: `artifact` is the file for the command of every other agent.

## Writing the file with `mirror`

`mirror` reads the user configuration of one agent and writes it into a vibe file for other agents. It copies MCP servers, and with `--include` also skills and instructions. It writes your user vibe file, or the file that `--write` names. A relative `--write` path resolves against the folder you run the command in, and a leading `~` is your home folder.

```bash
setmyvibe mirror --from claude --to codex --write setmyvibe.toml
```

By default (`--secrets env`), `mirror` turns secrets into environment references and lists the variables you must set in `env_required`. It converts every header, the `env` values that look like secrets (a key such as `TOKEN`, `KEY`, or `PASSWORD`, or a value such as `Bearer ...` or `ghp_...`), and `env` values that are URLs with credentials. Other `env` literals stay. `--secrets inline` keeps every literal. A literal secret in `args` or `url` has no reference form: it stays in the file, and the result lists it in `warnings`. The recognition is by pattern, so read the file before you share it.

`mirror` always leaves the vibe file readable by you only (mode 0600), with both secret modes and also when the file already exists.

`mirror` edits an existing file in place. Only the changed keys of changed tables are rewritten: comments, order, `content_file`, and hooks with artifacts stay. A resource that the file already has is listed in `updated`. It keeps its `hosts` and gets the mirrored hosts too. Its other keys take the mirrored values, so a change that you made by hand to such a key is replaced, and a key that the mirrored server does not have, such as `host_options`, is removed. If the mirrored instructions differ from an entry that uses `content_file`, `mirror` replaces `content_file` with inline `content`.

If a file writes a kind as an inline array, such as `mcp = [...]`, `mirror` cannot change or add entries of that kind. It asks you to use `[[mcp]]` tables. A skill that SetMyVibe installed is skipped. A skill that is a broken link, or whose folder holds a link, is skipped too, and `skipped` names it.
