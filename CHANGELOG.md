# Changelog

This file lists the changes that users of SetMyVibe see. While the version starts with `0.`, a new
minor version can change the interface.

## 0.3.5

First public release.

- One vibe file declares MCP servers, skills, hooks, instructions, and settings for thirteen coding
  agents. The [host matrix](docs/reference/host-matrix.md) shows what each agent supports.
- `setmyvibe plan` shows each change and writes nothing. `setmyvibe apply --expect <plan_digest>`
  writes exactly that plan.
- `setmyvibe status` finds drift, missing entries, and conflicts. `setmyvibe remove` removes only what
  SetMyVibe wrote.
- Previews hide the secrets that SetMyVibe recognizes, and keep the commands that you approve readable.
- `setmyvibe mirror` reads the servers of one agent and adds them to the vibe file for other agents.
- The operations are also available in Python and, except `render`, as MCP tools (`setmyvibe-mcp`).
