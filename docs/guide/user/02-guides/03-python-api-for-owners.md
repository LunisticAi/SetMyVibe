# The Python API for tools that install themselves

A tool that wants to appear in coding agents describes its vibe as a `VibeDocument`, previews the plan, and applies the plan it previewed. The tool does not know where any agent keeps its files. The Python projection is the Stackemic stack facade: `api.stack(Configuration)` for the configuration operations and `api.stack(Mirroring)` for `mirror`. `setmyvibe.application()` returns `api`, the installed SetMyVibe application. It runs inside the application lifespan.

## The public surface

These names are the public Python surface of SetMyVibe. They follow semantic versioning: while the version is `0.x`, a breaking change raises the minor version.

- `setmyvibe.application()`, `setmyvibe.session()`, and `setmyvibe.Session`.
- The operations of `Configuration` (`setmyvibe.domains.configuration`) and `Mirroring` (`setmyvibe.domains.mirroring`), with their arguments.
- `setmyvibe.contracts.VibeDocument` and its sections.
- The schema 2 result of each operation. `src/setmyvibe/schema/v2.json` is its JSON Schema. The change statuses are the strings `create`, `update`, `keep`, `remove`, `adopt`, `conflict`, and `blocked`. The status states are `ok`, `drift`, `missing`, and `conflict`.
- `setmyvibe.contracts.ERROR_CLASSES` and the error codes.

Other modules are internal, also when you can import them.

## Synchronous callers

`setmyvibe.session()` is a context manager for synchronous code, such as a CLI or the handler of another Stackemic application. It runs the SetMyVibe lifespan on its own event loop in a worker thread and yields `Session(configuration, mirroring)`, the synchronous facades. A session prints no startup report on stderr. Use the facades only inside the `with` block:

Save this script as `install.py` in a project folder and run it there. It installs one MCP server into the project files of Claude Code and Codex.

```python
from pathlib import Path

from setmyvibe import session

vibe = {"owner": "memorykit", "mcp": [{"name": "memorykit", "command": "memorykit-mcp"}]}
root = str(Path.cwd())

with session() as setmyvibe:
    preview = setmyvibe.configuration.apply(vibe=vibe, host=["claude", "codex"], scope="project", project=root)
    result = setmyvibe.configuration.apply(
        vibe=vibe, host=["claude", "codex"], scope="project", project=root, expect=preview["plan_digest"]
    )
    print(result["summary"])
```

The block works with or without a running event loop in the caller, and inside another Stackemic application. An exception that leaves the block is raised as it is: a SetMyVibe error is the Stackemic error with its `code` (see Errors below), and an exception of your own code is the same object. Catch it after the block as you catch it inside the block:

```python
from stackemic.core.errors.types import StackemicError

from setmyvibe import session

try:
    with session() as setmyvibe:
        setmyvibe.configuration.plan(vibe={"owner": "memorykit"}, host=["unknown-agent"])
except StackemicError as error:
    if error.code != "invalid_input":
        raise
    print(error.code)
```

Async code uses `api.astack(...)` inside `api.app.router.lifespan_context(api.app)`, as below.

## Environment

Each operation reads the environment of the process when it runs: `HOME` (`USERPROFILE` on Windows), `PATH`, `SETMYVIBE_CONFIG_DIR`, `SETMYVIBE_STATE_DIR` (the ledger and the journals), and `SETMYVIBE_DATA_DIR` (the skill store). To run against a sandbox, set these variables before the call. Agent detection looks for executables on `PATH` and for configuration folders under `HOME`.

This script adds an MCP server and a hook to the agents that it can configure. It writes to your user configuration.

```python
import asyncio

from setmyvibe import application
from setmyvibe.contracts import VibeDocument
from setmyvibe.domains.configuration import Configuration

api = application()

HOOK_SOURCE = 'print("memorykit is ready")\n'

vibe = VibeDocument.model_validate(
    {
        "owner": "memorykit",
        "mcp": [{"name": "memorykit", "command": "memorykit-mcp", "startup_timeout_seconds": 120}],
        "hook": [
            {
                "id": "memorykit-warmup",
                "event": "user_prompt_submit",
                "command": ["python", "{artifact}"],
                "artifact": {"filename": "warmup.py", "content": HOOK_SOURCE},
            }
        ],
    }
)

async def main() -> None:
    async with api.app.router.lifespan_context(api.app):
        configuration = api.astack(Configuration)
        preview = await configuration.apply(vibe=vibe, host=["installed"])
        if preview["summary"]["conflict"] == 0:
            result = await configuration.apply(vibe=vibe, host=["installed"], expect=preview["plan_digest"])
            print(result["summary"])

asyncio.run(main())
```

## The operations

`hosts()` returns `detections`: one item per supported agent, with `host_id`, `display_name`, `installed`, `configurable`, `version`, `executable`, `config_root`, and `reasons`. The `host_id` values are the agent ids that `host` accepts. `status(owner=..., scope=..., project=...)` returns `rows` (`host_ids`, `scope`, `resource_id`, `state`, `path`) and `pending_journals`; without `scope`, it covers every scope.

A `host` list of agent ids selects these agents with no detection: an agent that is not installed on this machine is still written. `installed` selects the configurable agents, and `all` selects every agent.

`Configuration` has `hosts`, `skill_folders`, `plan`, `render`, `apply`, `status`, `doctor`, `remove`, `recover`, and `sync`; `Mirroring` has `mirror`. They take the same arguments as the CLI and return the schema 2 result. A relative `project` or `vibe_file` resolves against the working folder of your program, and a leading `~` is the home folder. `plan` writes nothing. `apply`, `remove`, and `sync` write only when `expect` equals the `plan_digest` of the plan; a stale digest raises `stale_plan`. `apply` also recovers an interrupted earlier apply and locks the agents. Pass the vibe as `vibe=` (a `VibeDocument`) or `vibe_file=` (a path), not both. `remove` deletes the agent links and the store entries of the owner. A link that points directly at the declared source folder moves to the skill store at the next apply, without `take_over`. A change of `install_mode` of an installed skill is an update in both directions: from `symlink` to `copy`, apply replaces the link with a standalone copy and removes the store entry; from `copy` to `symlink`, it replaces the copy with a link into the store. A link or copy that was changed by hand stays a conflict. `status` reports `drift` and `doctor` names the cause when a store entry changed or a skill link points elsewhere. SetMyVibe does not check where a source folder comes from: the consumer decides which checkout to declare.

A conflict change carries `before`: the entry that the location holds now, with the recognized secrets redacted. An owner reads it to decide whether an entry that it did not record is its own, for example an entry that an earlier version of the owner wrote with the same command, and passes that resource id in `take_over`.

`render(host=..., vibe=...)` returns the entry that one agent keeps for each MCP server of the vibe, without a write: `entries` holds the `resource_id`, the `location` (`path` and `selector`), and the `value` in the agent's own shape. The result is the entry of the agent's configuration file, whatever is installed or running. The values are not redacted, and `render` is not an MCP tool. A vibe with another kind of resource raises `invalid_input`.

The sections of a `VibeDocument` mirror the tables of the vibe file: `mcp`, `skill`, `hook`, `instructions`, `setting`, and `raw_setting`. A `VibeDocument` also has a `legacy` section, which the vibe file does not have (see Adopt entries below). Use `{"env": "NAME"}` for a value that the agent reads from the environment. A hook artifact holds a `filename` and either a `path` or the `content`.

## Shared skill folders

Several agents read the same skill folder: at the user scope, `~/.agents/skills` is read by codex, opencode, pi, cursor, antigravity, devin, cline, junie, amp, and zed, and `~/.claude/skills` by claude, opencode, cursor, and devin. A skill change lists every agent that reads its folder and asks for the same skill, also the agents that you did not select. `plan(vibe=vibe, host=["pi"])` installs each skill where the plan for all agents does, and its change lists every reader of that folder. When the selected agent asks for another source than the agent that owns the folder, the change is blocked with `conflicts with <agent> at <path>`. `remove(owner=..., host=[...])` removes a shared folder when it selects any reader. Next steps name only the selected agents.

`skill_folders(scope="user", project=None)` returns `folders`: each skill folder of the scope with the ids of the agents that read it, in host order. It detects nothing and creates no folder. Use it to group agents by folder instead of a copy of the host data:

```python
from setmyvibe import session

with session() as setmyvibe:
    for folder in setmyvibe.configuration.skill_folders()["folders"]:
        print(folder["path"], folder["host_ids"])
```

## Skills in a project

A project vibe (`scope="project"`) is often committed with the repository, so its result must not depend on the machine.

- A skill without `install_mode` is a `copy` at project scope and a `symlink` at user and `local` scope. An explicit `install_mode` wins. A project copy holds the same bytes as the source on every system, plus the converted frontmatter (see [Supported agents](../03-reference/01-hosts.md)), and writes nothing outside the project: no store entry.
- A skill whose destination is its declared source is kept. For example, Codex reads `.agents/skills/<id>`, and a source in that folder is already in place. The change has the status `keep` and the note `the destination is the source`. SetMyVibe records no ownership of that folder, never writes it, and never deletes it, also in `remove`.
- Each project copy holds a `.setmyvibe-owner` file with the owner, the skill id, and the hash of the other files of the copy. It holds no path. When a skill leaves the vibe, `apply` removes the copies of the owner that the vibe no longer has, also without a ledger record: in a fresh clone, on another machine, or after the checkout moved. A copy whose files no longer match its marker is a `conflict` with the reason `changed outside setmyvibe`. A folder without a marker, or with the marker of another owner, is never touched.
- After a checkout moved, the copies at the new path are adopted at the next `apply`. Two clones of one repository have separate records.

Commit the marker files with the copies.

## Adopt entries that you already wrote

To replace entries that your tool wrote without SetMyVibe, add `legacy` items to the `VibeDocument`. The vibe file has no such table. Each one names a host, a file alias, a path of keys, and a `match` mapping. An entry is yours when it is a mapping that holds every key of `match` with an equal value:

This script previews the change and writes nothing:

```python
from setmyvibe import session

vibe = {
    "owner": "memorykit",
    "mcp": [{"name": "memorykit", "command": "memorykit-mcp"}],
    "legacy": [{"host": "opencode", "file": "config", "selector": ["mcp", "memorykit"], "match": {}}],
}

with session() as setmyvibe:
    print(setmyvibe.configuration.plan(vibe=vibe, host=["opencode"])["summary"])
```

An empty `match` matches every entry. For a list, `match` is tested against each item. Each matched entry becomes a `remove` change in the same apply that writes the new entry. SetMyVibe writes only current agent formats and contains no code for old formats.

## Errors

Every error derives from `SetmyvibeError` and carries a stable `code` and an HTTP-like `status`. The CLI and the MCP server report both. The Python projection raises a Stackemic error whose `code` is the same code: `InvalidInputError` (`invalid_input`, 422), `PathEscapeError` (`path_escape`, 422), `CodecError` (`codec_error`, 422), `ConflictError` (`conflict`, 409), `PlanStaleError` (`stale_plan`, 409), `BlockedError` (`blocked`, 423), `JournalPendingError` (`journal_pending`, 423), `LockTimeoutError` (`lock_timeout`, 423), `ApplyError` (`apply_failed`, 424), `RollbackError` (`rollback_failed`, 424), and `HostCommandError` (`host_command_failed`, 424). `setmyvibe.contracts.ERROR_CLASSES` lists every class. A failed apply rolls back every change that it can. When a file or an MCP entry changed after SetMyVibe wrote it, that target stays: `RollbackError` and the operation log name each target that stays, and the journal stays, so `recover` (and the next `apply` in the same scope) raises `JournalPendingError` with the same names until you fix them by hand.

## Interrupted applies

An apply writes a journal before its first change. When the process stops during an apply, each file of that apply holds its old content or its new content, never a mix: SetMyVibe replaces a file in one step, and it builds a skill copy in a hidden temporary folder next to the destination, then moves it in one step. A stopped process can leave that temporary folder. The next operation recovers the journal: a journal that verified every change rolls forward, and any other journal rolls back. `recover()` does the same at once. It is always safe to call before your own recovery.

Each journal belongs to the scope of its apply. A journal that cannot be recovered blocks `plan`, `apply`, and `remove` in its own scope only: a stuck apply in one project does not block another project or the user scope. `recover`, `sync`, and `mirror` raise `JournalPendingError` for any such journal. A journal whose `journal.json` is damaged or incomplete has no known scope, so it blocks every scope, and its state is `unreadable`. `status` lists the journals that wait in `pending_journals` (`operation_id`, `scope`, `state`, `path`), and `doctor` fails a `journal-pending` check for each one. `status(scope="project", project=...)` shows the journals of one project.
