from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import jsonschema
import pytest

from setmyvibe.contracts import Detection, EnvRef, Instructions, McpServer, RawSetting, Vibe
from setmyvibe.domains.configuration.contracts import Check, DoctorReport, RecoveryReport, StatusRow
from setmyvibe.domains.configuration.engine import payloads as output
from setmyvibe.domains.mirroring.engine.payloads import mirror_payload
from setmyvibe.shared.engine.envelope import load_schema
from setmyvibe.shared.engine.hashing import content_hash
from setmyvibe.shared.engine.hosts.codex import CODEX
from tests.fakes.world import World


def _vibe() -> Vibe:
    return Vibe(
        owner="o",
        resources=(McpServer(name="s", command="srv", env={"TOKEN": "s3cr3t", "REF": EnvRef("REF")}),),
    )


def _plan(tmp_path: Path):  # type: ignore[no-untyped-def]
    return World([CODEX]).plan(_vibe())


def test_every_payload_validates(tmp_path: Path) -> None:
    schema = load_schema()
    plan = _plan(tmp_path)
    detection = Detection(
        host_id="claude",
        display_name="Claude Code",
        installed=True,
        configurable=True,
        version="1.0",
        executable=tmp_path / "claude",
        config_root=tmp_path,
        reasons=("found",),
    )
    row = StatusRow(("codex",), "user", "mcp:s", "ok", tmp_path / "c.toml")
    payloads = [
        output.plan_payload("plan", plan, applied=False),
        output.plan_payload("apply", plan, "/log", applied=True),
        output.detections_payload([detection]),
        output.detections_payload([detection], matrix="| a |"),
        output.status_payload([row]),
        output.doctor_payload(DoctorReport((Check("x", True, "ok"), Check("y", None, "skip", "claude", "mcp:s")))),
        output.recover_payload(RecoveryReport((("op", "rolled-back"),))),
        mirror_payload("/f.toml", ["TOKEN"], ["mcp:y"], ["mcp:x"], ["mcp:z: url holds a literal secret"]),
        output.sync_payload([plan], False),
    ]
    for payload in payloads:
        jsonschema.validate(payload, schema)


def test_plan_payload_redacts_literals(tmp_path: Path) -> None:
    payload = output.plan_payload("plan", _plan(tmp_path), applied=False)
    text = str(payload)
    assert "s3cr3t" not in text and "REF" in text


def _secret_vibe(secret: str) -> Vibe:
    return Vibe(
        owner="o",
        resources=(
            McpServer(name="s", command="srv", args=("--token", secret), env={"A": secret}),
            McpServer(name="h", url=f"https://me:{secret}@x.invalid/?api_key={secret}"),
            RawSetting(host="fake", file="config", selector=("env", "API_KEY"), value=secret),
            Instructions(id="i", content=f"export API_KEY={secret}\n"),
        ),
    )


def test_no_field_of_a_plan_payload_shows_a_secret(tmp_path: Path) -> None:
    from tests.fakes.host import FAKE

    world = World([FAKE])
    world.apply(world.plan(_secret_vibe("old-hunter2")))
    for vibe, owner_secret in ((_secret_vibe("new-hunter2"), "hunter2"), (Vibe(owner="o", resources=()), "hunter2")):
        payload = output.plan_payload("plan", world.plan(vibe), applied=False)
        jsonschema.validate(payload, load_schema())
        text = str(payload)
        assert owner_secret not in text
        assert content_hash("old-hunter2") not in text and content_hash("new-hunter2") not in text


@pytest.mark.parametrize("index", range(4))
def test_plan_digest_follows_a_hidden_value(tmp_path: Path, index: int) -> None:
    from tests.fakes.host import FAKE

    world = World([FAKE])
    first, second = (
        world.plan(Vibe(owner="o", resources=(_secret_vibe(s).resources[index],))) for s in ("one-s", "two-s")
    )
    shown = [output.plan_payload("plan", p, applied=False)["changes"] for p in (first, second)]
    assert shown[0] == shown[1]
    assert output.plan_digest(first) != output.plan_digest(second)


def test_reason_and_notes_are_redacted(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    change = replace(plan.changes[0], reason="bad API_KEY=hunter2", notes=("see https://a:hunter2@x.invalid/",))
    assert "hunter2" not in str(output.change_payload(change))


def test_plan_digest_is_stable(tmp_path: Path) -> None:
    world = World([CODEX])
    first = output.plan_digest(world.plan(_vibe()))
    assert re.fullmatch("[0-9a-f]{64}", first)
    assert output.plan_digest(world.plan(_vibe())) == first


def test_plan_digest_follows_the_files(tmp_path: Path) -> None:
    world = World([CODEX])
    before = output.plan_digest(world.plan(_vibe()))
    world.apply(world.plan(_vibe()))
    applied = output.plan_digest(world.plan(_vibe()))
    assert applied != before
    (world.home / ".codex" / "config.toml").write_text("# foreign change\n", encoding="utf-8")
    assert output.plan_digest(world.plan(_vibe())) not in {before, applied}


def test_plan_digest_follows_the_notes(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    noted = replace(
        plan, changes=tuple(replace(c, notes=(*c.notes, "writes through the link a to b")) for c in plan.changes)
    )
    assert output.plan_digest(noted) != output.plan_digest(plan)


def test_plan_digest_follows_take_over(tmp_path: Path) -> None:
    world = World([CODEX])
    plain = output.plan_digest(world.plan(_vibe()))
    taken = output.plan_digest(world.plan(_vibe(), take_over={"mcp:demo"}))
    assert plain != taken


def test_doctor_payload_has_ok() -> None:
    schema = load_schema()
    for ok in (True, False):
        payload = output.doctor_payload(DoctorReport((Check("x", ok, "d"),)))
        jsonschema.validate(payload, schema)
        assert payload["ok"] is ok


def test_sync_payload_has_digest(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    payload = output.sync_payload([plan], False)
    assert payload["plan_digest"] == output.sync_digest([plan])
    assert payload["plan_digest"] != output.sync_digest([])


def test_change_payload_carries_the_redacted_existing_value(tmp_path: Path) -> None:
    from tests.fakes.host import FAKE

    world = World([FAKE])
    config = world.home / ".fake" / "config.jsonc"
    config.parent.mkdir(parents=True)
    config.write_text('{"servers": {"s": {"command": "theirs", "env": {"TOKEN": "old-s3cr3t"}}}}\n')
    vibe = Vibe(owner="o", resources=(McpServer(name="s", command="srv"), McpServer(name="t", command="new")))
    payload = output.plan_payload("plan", world.plan(vibe), applied=False)
    jsonschema.validate(payload, load_schema())
    changes = {c["resource_id"]: c for c in cast(list[dict[str, Any]], payload["changes"])}
    assert changes["mcp:s"]["status"] == "conflict"
    assert changes["mcp:s"]["before"] == {"command": "theirs", "env": {"TOKEN": "‹redacted›"}}
    assert changes["mcp:t"]["status"] == "create"
    assert changes["mcp:t"]["before"] is None
    assert "old-s3cr3t" not in str(payload)
