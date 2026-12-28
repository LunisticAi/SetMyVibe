from __future__ import annotations

# Subprocess driver: applies a scripted vibe to the fake hosts. Run with PYTHONPATH set to the repository root.
import sys
from pathlib import Path

from setmyvibe.contracts import Instructions, McpServer, Setting, Skill, Vibe
from tests.fakes.host import FAKE, FAKE_CLI, FAKE_TOML
from tests.fakes.world import World


def build(scenario: str, home: Path) -> Vibe | None:
    folder = home / "skills-src" / "sk"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text("---\nname: sk\ndescription: Test skill.\n---\n")
    base = (
        McpServer(name="s", command="srv", args=("a",) if scenario == "v1" else ("b",)),
        Skill(id="sk", source=folder),
        Instructions(id="rules", content="Be kind."),
        Setting(key="fake.tags", value=["a", "b"]),
    )
    if scenario in ("v1", "v2"):
        return Vibe(owner="o", resources=base)
    return None


def main() -> int:
    scenario = sys.argv[1]
    world = World([FAKE, FAKE_TOML, FAKE_CLI])
    vibe = build(scenario, world.home)
    plan = world.plan(vibe) if vibe is not None else world.remove_plan("o")
    world.apply(plan)
    return 0


if __name__ == "__main__":
    sys.exit(main())
