# Install the tool and try it live

This page is for maintainers of SetMyVibe. To use SetMyVibe, see [Install SetMyVibe and apply a first configuration](../../user/01-start/01-install-and-first-apply.md).

The `Makefile` installs the current `main` as the machine-wide `setmyvibe` tool and tries it on the agents of your machine. Run `make help` for every target. The test targets (`test-unit`, `test-contract`, `test-surfaces`, `test-fault`, `test-concurrency`, `test-architecture`, `e2e`) and `lint` and `type` run the commands of the test layout; `make check` runs all of them.

## Install

`make preprod-install` does these steps in order and stops at the first failure:

1. `preprod-source-check`: the checkout must be on `main` with no uncommitted change. When the repository has an `origin` remote, `main` must also equal `origin/main`.
2. `check`: the repository tree guard, ruff, the format check, pyright, every test target, and the end-to-end series with the fake host CLIs.
3. `preprod-stop`: stops the Stackemic runtime of the installed tool, with the Stackemic of that tool.
4. `uv sync --locked`, then `stackemic tool install .` for a first install, or `stackemic tool upgrade setmyvibe` when the tool is already installed. Stackemic builds the wheel and the local Stackemic packages from clean source folders, installs them with the versions of `uv.lock` in one uv tool, and keeps the previous wheels for a rollback.
5. `preprod-record-commit`: writes the commit of `main` to `setmyvibe-commit.txt` in the folder of the uv tool.
6. `stackemic tool doctor setmyvibe`: checks the installed exports, scripts, dependencies, and payload.
7. `preprod-info`: prints the installed version and surfaces from `stackemic tool list`, the recorded commit, `setmyvibe version`, and `setmyvibe hosts`.

`make preprod-info` shows `commit: unknown` when the tool was installed or upgraded without `make preprod-install`.

`make preprod-uninstall` stops the runtime and runs `stackemic tool uninstall setmyvibe`. `UV_TOOL_DIR` and `UV_TOOL_BIN_DIR` move the install, for example to try the recipe without replacing the machine-wide tool.

## Try it on your agents

`make preprod-smoke` runs `scripts/preprod_smoke.py` with the installed tool and a demo vibe: owner `setmyvibe-preprod`, one MCP server named `setmyvibe-preprod` that runs `tests/integration/e2e/mcp_stdio_server.py`. It plans for every detected agent, prints each change, plans again, and checks that no agent file changed. It writes no agent file.

`make preprod-smoke-apply CONFIRM=yes` changes your real agent configuration for a short time. After the plan checks, it applies the demo server with the `plan_digest` of its preview, checks that `status` reports `ok`, and asks each installed agent that has a reader in `tests/integration/e2e/agents.py` to load the server: Claude Code and Pi must connect to it. Claude Code checks a server only in a trusted folder, so the smoke accepts the trust dialog for its temporary project in `~/.claude.json` and removes that project entry at the end. Then it removes the owner with the digest of the remove preview, checks that no agent loads the server, and checks that every touched file holds its first content; the result names each file that differs. In `.claude.json` only the MCP entries are compared, because Claude Code rewrites its other keys while it runs, and a missing `.claude.json` counts as a file without MCP entries. The remove step runs even when an earlier step fails. Without `CONFIRM=yes`, the target exits with code 2 and changes nothing.

Do not run `make preprod-install`, `make preprod-uninstall`, or `make preprod-smoke-apply CONFIRM=yes` unless the user asks: they replace the machine-wide tool or change the real agent configuration. To try the recipes, set `UV_TOOL_DIR` and `UV_TOOL_BIN_DIR` to a temporary folder, run `uv run stackemic tool install .`, pass `PREPROD_BIN=<that folder>/setmyvibe`, and run the smoke with `HOME` and the `SETMYVIBE_*_DIR` variables set to a temporary folder.
