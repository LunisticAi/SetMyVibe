# The command line, the MCP server, and the JSON contract

`setmyvibe <command> [options]`. Each command prints one JSON object on standard output. `setmyvibe version` prints only `{"version": "..."}`. There is no `--version` option.

## Commands

| Command | What it does |
| --- | --- |
| `hosts [--matrix]` | Lists the agents and how SetMyVibe found them. `--matrix` adds what each agent supports. |
| `plan` | Shows the changes that `apply` would make, with their `plan_digest`. The plan itself writes no agent file, but an interrupted apply of the same scope is finished or undone first. `plan` reads the files that the vibe names. |
| `render --host HOST --vibe JSON [--scope user\|project\|local] [--project PATH]` | Shows the entry that one agent keeps for each MCP server of the vibe, in that agent's own shape, with its file and its path of keys. It writes nothing, and the result does not depend on what is installed or running. The values are not redacted. It is not an MCP tool. |
| `apply [--expect DIGEST]` | Without `--expect`, shows the plan and writes nothing. With the digest of that plan, writes it. |
| `status --owner TEXT [--scope user\|project\|local] [--project PATH]` | Shows `ok`, `drift`, `missing`, or `conflict` per recorded resource, and the journals that wait for recovery (`pending_journals`). `--scope` shows one scope. An interrupted apply is finished or undone first, when that is possible. |
| `doctor [--owner TEXT] [--live]` | Checks that files parse, commands exist, skill links resolve, and hook scripts compile. `--live` also asks `claude mcp get`. The field `ok` is false when a check fails. An interrupted apply is finished or undone first, when that is possible. |
| `remove --owner TEXT [--expect DIGEST]` | Removes everything an owner applied. Without `--expect`, it shows the plan and writes nothing. |
| `recover` | Finishes or undoes every interrupted apply. A journal that cannot be recovered stays, and the command fails with `journal_pending`. |
| `mirror --from HOST --to HOST... [--include KINDS] [--secrets env\|inline] [--write FILE] [--env-names JSON]` | Copies MCP servers (and with `--include`, skills and instructions) into the vibe file. `--secrets env` (default) turns secrets into environment references; `--secrets inline` keeps literals. In both modes, only you can read the file. It edits an existing file in place and lists the changed resources in `updated` (see [The vibe file format](01-vibe-file.md)). Skill folders that SetMyVibe installed are skipped. `--env-names` maps `server.KEY` to the environment variable name to use. |
| `skill_folders` | Lists each skill folder of the scope and the agents that read it. It writes nothing. |
| `sync [--expect DIGEST]` | Applies known vibes to agents that appeared after the last apply. Without `--expect`, it shows the plans and writes nothing. |
| `version` | Prints the SetMyVibe version. |

`plan`, `apply`, and `remove` share these options: `--host` (an agent id, `installed`, or `all`; repeat it for several), `--scope user|project|local`, `--project PATH` (default: the current folder), and `--take-over RESOURCE_ID` (repeatable). `plan` and `apply` add `--vibe-file FILE` (the vibe as one JSON value is `vibe` over MCP and Python). `remove` needs `--owner`. `local` is the Claude Code scope for personal project settings.

### Paths that you pass

A relative `--project` or `--vibe-file` resolves against the folder you run the command in, and a leading `~` is your home folder. The Python arguments `project` and `vibe_file` follow the same rule with the working folder of your program. An MCP client passes no folder, so over MCP a relative path resolves against the working folder of the server process.

## Plan, then write

Nothing prompts. A command that changes agent files writes only when you pass the `plan_digest` of the plan you reviewed. The digest changes when the vibe, the files, or `--take-over` change, so a stale digest cannot write. A change of only a value that the preview hides still changes the status and the `plan_digest`, although its diff can be empty.

This script needs [jq](https://jqlang.org/) to read the digest from the output:

```bash
digest=$(setmyvibe plan --vibe-file setmyvibe.toml | jq -r .plan_digest)
setmyvibe apply --vibe-file setmyvibe.toml --expect "$digest"
```

## Conflicts

A conflict means that an entry changed after SetMyVibe wrote it, or that an entry with the same name already exists. `plan` shows it in `summary.conflict`. `apply` refuses a plan with conflicts, even with the right digest. Pass `--take-over mcp:name` to overwrite one entry on purpose, then use the digest of the new plan. `sync` checks every plan for conflicts before it writes any of them.

## Exit codes and errors

| Code | Meaning |
| --- | --- |
| 0 | Success. |
| 1 | The operation failed. The error code tells which failure. |
| 2 | Invalid input: a usage error (an unknown option, a bad choice, or a missing required option), or an error with status 400 or 422. |

A failed operation prints `Error [<code>, status <status>]: <message>`. Read the error code from that line. A JSON object with a `detail` field follows only when it adds something to the line.

| Error code | Status | Meaning |
| --- | --- | --- |
| `setmyvibe_error` | 422 | Any other SetMyVibe error. |
| `invalid_input` | 422 | Invalid input, a missing vibe file, or an unknown agent. |
| `path_escape` | 422 | A write target is outside the allowed roots. |
| `codec_error` | 422 | A file does not parse. |
| `conflict` | 409 | A conflict needs a decision. |
| `stale_plan` | 409 | The plan changed after you reviewed it, or `--expect` is not its digest. |
| `blocked` | 423 | Something blocks the operation. |
| `journal_pending` | 423 | The journal of an interrupted apply cannot be recovered. |
| `lock_timeout` | 423 | Another SetMyVibe process holds a lock. |
| `apply_failed` | 424 | A change failed and was rolled back. |
| `rollback_failed` | 424 | A rollback failed. |
| `host_command_failed` | 424 | A host command failed. |

If `journal.json` of an interrupted apply is damaged or incomplete, SetMyVibe cannot tell which scope it belongs to. The `journal_pending` error names the journal folder, and the journal blocks `plan`, `apply`, `remove`, and `recover` in every scope. `status` and `doctor` list it as pending, with the state `unreadable` and an empty scope. Check the agent files by hand, then delete that folder.

## JSON output

Every output is one object with `"schema": 2`. Every output has `schema`, `command`, and `log_path`. A plan output adds `owner`, `scope`, `hosts`, `plan_digest`, `changes`, `summary`, `next_steps`, and `applied`. Each change has the agent ids, the resource id, the status, the location, a `diff`, the existing value `before` (`null` when the location holds no entry), the `shell_command` (with `host_options` applied), a `reason`, and `notes`. `mirror` outputs `vibe_file`, `env_required`, `updated`, `skipped`, and `warnings`. `sync` outputs a list of plans and one `plan_digest` for all of them. `doctor` adds `ok`. `render` adds `host_id`, `display_name`, and `entries`: each entry has the `resource_id`, the `location`, and the `value`. The file `src/setmyvibe/schema/v2.json` is the JSON Schema of every output. The schema version changes only with a breaking change.

Operation logs, the files that `log_path` names, are created with mode 0600, so only you can read them.

## What a preview shows and hides

The previews of `plan`, `apply`, `sync`, and `remove` hide literal secrets in `diff`, `before`, `shell_command`, `reason`, and `notes`. SetMyVibe recognizes them by pattern: `env` and header values, keys and key paths with secret names, secret options and assignments, the short password option of a known program (such as `redis-cli -a`, `docker login -p`, `sshpass -p`, and `mysql -p`), known token prefixes, and the user part and secret query values of a URL. References to environment variables stay visible.

A command stays visible, because it is what you approve. This includes a command inside a hidden value, such as `$(...)`, and the text that a program gives to a shell, such as the text after `bash -c`. For another program, SetMyVibe hides the whole value.

**A secret that matches no pattern is shown.** Read a preview before you share it.

- A UTF-8 file that apply writes, such as a hook script or a whole instruction file, has a text diff, and `before` holds its redacted text. A binary file shows its size and `sha256`.
- A skill that the plan installs or updates lists its file names in `notes`, scripts first: at most 20 names, then the number of the others.
- When a linked folder takes a project or `local` change outside the project, `notes` gives the real path. The plan is not blocked.

## The MCP server

`setmyvibe-mcp` serves these tools over standard input and output:

- Read-only hint: `hosts`, `skill_folders`, `plan`, `status`, `doctor`.
- Destructive hint: `apply`, `remove`, `recover`, `sync`.
- Neither: `mirror`, which only adds to the vibe file or changes entries in it.

`plan`, `status`, and `doctor` can still finish or undo an interrupted apply. `render` is not an MCP tool, because it returns values as written. The rule of the CLI holds for the tools: `apply`, `remove`, and `sync` write only when `expect` equals the `plan_digest` of the plan. A failed tool call reports the error code in its message. Add the server to an agent with the command `setmyvibe-mcp`:

```json
{ "mcpServers": { "setmyvibe": { "command": "setmyvibe-mcp" } } }
```
