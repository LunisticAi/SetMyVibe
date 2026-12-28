# Security policy

## Report a vulnerability

Do not open a public issue. Report the problem privately with
[GitHub Security Advisories](https://github.com/LunisticAi/setmyvibe/security/advisories/new).

Tell us:

- the version of SetMyVibe (`setmyvibe version`), your operating system, and the agent;
- what an attacker can do, and what they need for it;
- a small vibe file and the commands that show the problem. Replace each secret with a fake value.

We answer in the advisory, prepare the fix there, and publish the advisory with the fixed release.
We name you in it if you want.

## Supported versions

| Version | Security fixes |
| --- | --- |
| `0.3.x` | Yes |
| Earlier than `0.3` | No |

Fixes go to the current minor version.

## What SetMyVibe does with your files and secrets

- SetMyVibe changes the configuration of your agents, and that configuration can start programs. Read
  the plan before you apply a vibe file that somebody else wrote.
- Write a secret as a reference, `{ env = "NAME" }`. An agent that has no syntax for a reference gets
  the value itself in its user file, and the plan says so. In a project file, SetMyVibe blocks such an
  entry, so that the secret does not reach Git.
- The previews of a plan hide the secrets that SetMyVibe recognizes by pattern: `env` and header values,
  keys and options with secret names, known token prefixes, and the secret parts of a URL. If a preview
  shows one of these, report it as a vulnerability. A secret that matches no pattern is shown, so read a
  preview before you share it.
- `setmyvibe render` shows the entry of an agent as it is, with its values. Do not send its output to
  other people or to a log.

[Secrets: environment references](docs/guide/user/02-guides/01-vibe-file.md#secrets-environment-references)
has the details for each agent.
