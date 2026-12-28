# Contribute to SetMyVibe

Thank you for your help. Bug reports, documentation fixes, and support for a new agent are all
welcome. For a new feature or a change of the vibe file, open an issue first, so that we agree on the
design before you write the code.

## Set up

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and Python 3.11 or later.
SetMyVibe is a [Stackemic](https://github.com/LunisticAi/Stackemic) application. Until the Stackemic
packages are on PyPI, clone both repositories into the same folder:

```bash
git clone https://github.com/LunisticAi/Stackemic.git
git clone https://github.com/LunisticAi/setmyvibe.git
cd setmyvibe
make install-dev
make test-unit
```

## Find your way

| Folder | Content |
| --- | --- |
| `src/setmyvibe/domains/` | The operations: plan, apply, status, remove, and mirror |
| `src/setmyvibe/shared/engine/hosts/` | One module for each agent |
| `src/setmyvibe/shared/engine/codecs/` | Changes in JSON, TOML, and Markdown files that keep the rest of the file |
| `src/setmyvibe/integrations/` | The file system and the programs of the agents |
| `tests/` | Unit, integration, conformance, and architecture tests |
| `.docsdoc/templates/` | The source of the pages in `docs/guide/` |

[The architecture](docs/guide/developer/01-architecture/01-overview.md) explains how the parts work
together. To support another agent, start with
[Add a host](docs/guide/developer/02-hosts/01-add-a-host.md).

## Make a change

1. Create a branch.
2. Write a test that fails without your change.
3. Make the change. Run the tests that cover it.
4. Update the documentation that the change makes wrong, and add a line to
   [CHANGELOG.md](CHANGELOG.md) when users see the change.
5. Run `make check`, then open a pull request.

| Command | What it runs |
| --- | --- |
| `make lint` | Ruff and the format check |
| `make type` | Pyright |
| `make test-unit` | The unit tests |
| `make test-contract` | Each agent against its contract |
| `make e2e` | The end-to-end tests with fake agents |
| `make check` | All of the above, and the other test groups |
| `make ci` | What the `ci` workflow runs on Linux: also the secret scan, the package, and Python 3.11 to 3.14 |

The tests never touch your real home folder. These targets do change your computer, so run them only
when you want that: `make preprod-install`, `make preprod-uninstall`, and `make preprod-smoke-apply`.
[The test layout](docs/guide/developer/03-testing/01-test-layout.md) names the command for each part.

### Documentation

Do not edit the pages in `docs/guide/` or the `AGENTS.md` files: a tool writes them from
`.docsdoc/templates/`. Change the template. The maintainers write the pages again before a release.
`docs/reference/host-matrix.md` comes from `setmyvibe hosts --matrix`.

## Open a pull request

Say what changed, why, and which tests you ran. A maintainer reviews the pull request and starts the CI
workflow, which must pass.

By contributing, you agree that your work is published under the
[Mozilla Public License 2.0](LICENSE).

## Get help

- Open an issue for a bug, a question, or an idea. Remove secrets from configuration files first.
- Report a security problem privately, as [SECURITY.md](SECURITY.md) describes.
