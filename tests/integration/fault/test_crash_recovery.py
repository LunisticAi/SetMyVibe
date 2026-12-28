from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.domains.configuration.contracts import ChangeStatus
from tests.fakes import api
from tests.integration.fault import support
from tests.integration.fault.driver import HOSTS, build

SCENARIOS = {"create": [], "update": ["v1"], "remove": ["v1"]}
RUN = {"create": "v1", "update": "v2", "remove": "remove"}


def _prepare(work: Path, scenario: str) -> None:
    for step in SCENARIOS[scenario]:
        done = support.run_driver(work, step)
        assert done.returncode == 0, done.stderr


def _discover() -> dict[str, tuple[list[str], dict[str, object], dict[str, object]]]:
    found: dict[str, tuple[list[str], dict[str, object], dict[str, object]]] = {}
    for scenario in SCENARIOS:
        work = support.make_work()
        _prepare(work, scenario)
        before = support.host_state(work)
        log = work / "checkpoints.log"
        done = support.run_driver(work, RUN[scenario], {"SETMYVIBE_TEST_CHECKPOINT_LOG": str(log)})
        assert done.returncode == 0, done.stderr
        found[scenario] = (log.read_text(encoding="utf-8").split(), before, support.host_state(work))
    return found


DISCOVERED = _discover()
CASES = [(scenario, name) for scenario, (names, _b, _a) in DISCOVERED.items() for name in names]


def test_checkpoints_cover_every_phase() -> None:
    for scenario, (names, before, after) in DISCOVERED.items():
        assert names[0] == "journal-written" and names[-1] == "ledger-written", scenario
        assert {"staged", "verified"} <= set(names)
        assert any(n.startswith("commit-0-") for n in names)
        assert before != after, scenario


@pytest.mark.parametrize(("scenario", "checkpoint"), CASES, ids=[f"{s}-{c}" for s, c in CASES])
def test_crash_then_recover(scenario: str, checkpoint: str) -> None:
    _names, before, after = DISCOVERED[scenario]
    work = support.make_work()
    _prepare(work, scenario)
    assert support.host_state(work) == before
    crashed = support.run_driver(work, RUN[scenario], {"SETMYVIBE_TEST_CRASH_AT": checkpoint})
    assert crashed.returncode == 97, crashed.stderr
    env = support.env_for(work)
    api.recover(env=env)
    state = support.host_state(work)
    assert state in (before, after), f"{scenario} at {checkpoint}"
    vibe = build("v2" if scenario == "update" else "v1", work / "home")
    plan = api.plan(vibe, hosts=HOSTS, env=env)
    assert not [c for c in plan.changes if c.status is ChangeStatus.CONFLICT]
    assert not list((work / "state" / "journal").glob("*"))
