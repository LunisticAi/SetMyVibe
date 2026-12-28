from __future__ import annotations

import sys
from pathlib import Path

from setmyvibe.contracts import Hook, HookEvent, Instructions, McpServer, Skill, Vibe
from tests.fakes import api
from tests.fakes.services import current_env

HOSTS = ["claude", "codex", "opencode"]


def build(scenario: str, home: Path) -> Vibe:
    source = home / "skills-src" / "sk"
    source.mkdir(parents=True, exist_ok=True)
    (source / "SKILL.md").write_text("---\nname: sk\ndescription: Test skill.\n---\n", encoding="utf-8")
    server = McpServer(name="m", command="srv", args=("a",) if scenario == "v1" else ("b",))
    hook = Hook(id="h", event=HookEvent.USER_PROMPT_SUBMIT, command=("echo", scenario), hosts=("codex",))
    rules = Instructions(id="rules", content="Be kind.", hosts=("opencode",))
    return Vibe(owner="o", resources=(server, hook, rules, Skill(id="sk", source=source)))


def main() -> int:
    scenario = sys.argv[1]
    env = current_env()
    if scenario == "remove":
        plan = api.remove("o", hosts=HOSTS, env=env)
    else:
        plan = api.plan(build(scenario, env.home), hosts=HOSTS, env=env)
    api.apply(plan, env=env)
    return 0


if __name__ == "__main__":
    sys.exit(main())
