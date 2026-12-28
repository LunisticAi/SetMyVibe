# Install SetMyVibe and apply a first configuration

SetMyVibe reads and changes the configuration of coding agents: MCP servers, skills, hooks, instruction files, and a few settings. You describe the configuration you want in one TOML file. SetMyVibe shows what it would change, applies the change atomically, and remembers what it wrote so that it can remove exactly that later.

This page takes about five minutes. You need Python 3.11 to 3.14 and `uv`. At least one supported agent should be installed or have a configuration folder: Claude Code, Codex, OpenCode, Pi, Cursor, GitHub Copilot in VS Code, Antigravity, Kiro, Devin, Cline, Junie, Amp, or Zed.

## Install

```bash
uv tool install setmyvibe
setmyvibe hosts
```

`setmyvibe hosts` lists every supported agent and says whether SetMyVibe found it. An agent counts as configurable when its executable is on `PATH` or its configuration folder exists. SetMyVibe only touches configurable agents unless you pass `--host`.

## Write a first vibe file

A vibe file is the complete desired state of one owner. The owner is the name under which SetMyVibe records what it wrote; it is `user` unless the file says otherwise. The file of the `user` owner lives in the SetMyVibe configuration folder: `~/.config/setmyvibe/setmyvibe.toml` on Linux, `~/Library/Application Support/setmyvibe/setmyvibe.toml` on macOS, and `%LOCALAPPDATA%\setmyvibe\setmyvibe.toml` on Windows. Create it with one MCP server and one instruction block:

```toml
[[mcp]]
name = "docs-search"
command = "uvx"
args = ["docs-search-mcp"]
env = { DOCS_TOKEN = { env = "DOCS_TOKEN" } }

[[instructions]]
id = "style"
content = "Answer in short sentences."
```

The token is a reference, not a value: the agent reads `DOCS_TOKEN` from your environment when it starts the server. SetMyVibe never stores secrets.

## Plan, apply, check, remove

`plan` and `apply` read your user vibe file. To use another file, add `--vibe-file FILE`. Replace `<plan_digest>` with the digest that the command before it printed.

```bash
setmyvibe plan
setmyvibe apply --expect <plan_digest>
setmyvibe status --owner user
setmyvibe remove --owner user
setmyvibe remove --owner user --expect <plan_digest>
```

- `plan` prints JSON. Its `changes` list has one entry per change, with its status (`create`, `update`, `keep`, `remove`, `adopt`, `conflict`, or `blocked`), the file it touches, the command line of each stdio MCP server, and a diff in which the literal secrets that SetMyVibe recognizes are hidden. It writes no agent file, and it prints the `plan_digest` of the plan.
- `apply --expect <plan_digest>` writes exactly the plan that you reviewed. Without `--expect`, `apply` shows the plan and writes nothing. After the change it prints the next steps for each agent, for example "Restart Codex." Run `apply` again: every change is `keep`, and no file changes.
- `status --owner user` reports each recorded resource as `ok`, `drift` (someone edited it), `missing`, or `conflict`.
- `remove --owner user` shows what it would delete. Add `--expect <plan_digest>` to delete it. It deletes only what SetMyVibe wrote. Comments, key order, and line endings of your files stay as they were.

If a plan shows `blocked`, SetMyVibe explains why: for example, Codex cannot store a disabled MCP server. A blocked change never stops the other changes, and it keeps the entry that an earlier apply wrote for the same resource.

## Next steps

Read [The vibe file format](../02-guides/01-vibe-file.md) to see every resource kind, and [The command line, the MCP server, and the JSON contract](../02-guides/02-cli-and-json.md) to run SetMyVibe from scripts.
