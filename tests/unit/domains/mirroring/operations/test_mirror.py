from __future__ import annotations

import json
from pathlib import Path

import pytest

from setmyvibe.contracts import EnvRef, Instructions, McpServer, ResourceKind, Skill, Vibe, resource_id
from setmyvibe.domains.configuration.operations.ledger import LedgerRecord
from setmyvibe.domains.mirroring.contracts import SecretMode
from setmyvibe.domains.mirroring.operations.mirror import _convert, literal_secrets, merge_into, mirror_vibe
from setmyvibe.shared.engine.vibe_file import update_vibe_file
from tests.fakes.host import FAKE
from tests.fakes.world import World


def _seed(world: World) -> None:
    config = world.home / ".fake" / "config.jsonc"
    config.parent.mkdir(parents=True)
    config.write_text(
        json.dumps(
            {
                "servers": {
                    "tok": {
                        "command": "srv",
                        "args": ["--x"],
                        "env": {
                            "TOKEN": "s3cr3t",
                            "REF": "${REF}",
                            "bad-token": "v",
                            "LOG_LEVEL": "info",
                            "bad-name": "w",
                        },
                    },
                    "web": {"url": "https://x.invalid"},
                }
            }
        )
    )


def _mirror(world: World, targets: tuple[str, ...] = ("faketoml",), include: set[ResourceKind] | None = None):  # type: ignore[no-untyped-def]
    return mirror_vibe(
        FAKE,
        targets,
        include=include or {ResourceKind.MCP},
        env=world.env,
        services=world.services,
    )


def test_mcp_secret_literals_become_env_refs(tmp_path: Path) -> None:
    world = World([FAKE])
    _seed(world)
    result = _mirror(world)
    (server,) = result.vibe.resources
    assert isinstance(server, McpServer)
    assert server.env["TOKEN"] == EnvRef("TOKEN") and server.env["REF"] == EnvRef("REF")
    assert server.env["bad-token"] == EnvRef("TOK_BAD_TOKEN")
    assert server.env["LOG_LEVEL"] == "info" and server.env["bad-name"] == "w"
    assert result.env_required == ("REF", "TOKEN", "TOK_BAD_TOKEN")
    text = update_vibe_file(None, None, result.vibe)
    assert "s3cr3t" not in text and "TOKEN" in text
    assert any("mcp:web" in s for s in result.skipped)


def test_mirror_converts_headers_and_inline_keeps_literals(tmp_path: Path) -> None:
    web = McpServer(name="web", url="https://x.invalid", headers={"Authorization": "Bearer abc"})
    assert _convert(web, None, ("codex",), SecretMode.ENV).headers["Authorization"] == EnvRef("WEB_AUTHORIZATION")
    assert _convert(web, None, ("codex",), SecretMode.INLINE).headers["Authorization"] == "Bearer abc"
    world = World([FAKE])
    _seed(world)
    result = mirror_vibe(
        FAKE, ("codex",), include={ResourceKind.MCP}, env=world.env, services=world.services, secrets=SecretMode.INLINE
    )
    (tok,) = result.vibe.resources
    assert isinstance(tok, McpServer)
    assert tok.env["TOKEN"] == "s3cr3t" and tok.env["REF"] == EnvRef("REF")
    assert result.env_required == ("REF",)


def test_targets_set_hosts(tmp_path: Path) -> None:
    world = World([FAKE])
    _seed(world)
    (server,) = _mirror(world, ("codex", "pi")).vibe.resources
    assert isinstance(server, McpServer) and server.hosts == ("codex", "pi")


def test_name_for_callback(tmp_path: Path) -> None:
    world = World([FAKE])
    _seed(world)
    result = mirror_vibe(
        FAKE,
        ("codex",),
        include={ResourceKind.MCP},
        env=world.env,
        services=world.services,
        name_for=lambda server, key: f"{server}_{key}".upper(),
    )
    (server,) = result.vibe.resources
    assert isinstance(server, McpServer) and server.env["TOKEN"] == EnvRef("TOK_TOKEN")


def test_skills_and_instructions_included(tmp_path: Path) -> None:
    world = World([FAKE])
    skill = world.home / ".shared-skills" / "sk"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("x")
    (world.home / ".fake").mkdir(parents=True)
    (world.home / ".fake" / "RULES.md").write_bytes(b"Be kind.\n")
    result = _mirror(world, include={ResourceKind.SKILL, ResourceKind.INSTRUCTIONS})
    kinds = {type(r) for r in result.vibe.resources}
    assert kinds == {Skill, Instructions}
    instr = next(r for r in result.vibe.resources if isinstance(r, Instructions))
    assert instr.id == "from-fake" and instr.content == "Be kind.\n"


@pytest.mark.needs_links
def test_store_backed_skill_is_skipped(tmp_path: Path) -> None:
    world = World([FAKE])
    store = world.env.skill_store_dir() / "o" / "sk" / "k"
    store.mkdir(parents=True)
    (store / "SKILL.md").write_text("x")
    root = world.home / ".shared-skills"
    root.mkdir(parents=True)
    (root / "sk").symlink_to(store, target_is_directory=True)
    result = _mirror(world, include={ResourceKind.SKILL})
    assert not [r for r in result.vibe.resources if isinstance(r, Skill)]
    assert "skill:sk (installed by SetMyVibe)" in result.skipped


def test_ledger_owned_copy_skill_is_skipped(tmp_path: Path) -> None:
    world = World([FAKE])
    folder = world.home / ".shared-skills" / "sk"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("x")
    record = LedgerRecord(
        owner="o",
        resource_id="skill:sk",
        kind="skill",
        host_ids=("fake",),
        scope="user",
        strategy="tree",
        path=folder,
        selector=(),
        operation="place_tree",
        content_hash="h",
    )
    result = mirror_vibe(
        FAKE,
        ("codex",),
        include={ResourceKind.SKILL},
        env=world.env,
        services=world.services,
        installed={record.location().key()},
    )
    assert not [r for r in result.vibe.resources if isinstance(r, Skill)]
    assert "skill:sk (installed by SetMyVibe)" in result.skipped


def test_merge_replaces_existing_ids_in_place() -> None:
    existing = Vibe(
        owner="user",
        resources=(
            McpServer(name="tok", command="mine", env={"LEVEL": EnvRef("LEVEL")}, hosts=("antigravity",)),
            McpServer(name="other", command="o"),
        ),
    )
    mirrored = Vibe(
        owner="user",
        resources=(
            McpServer(name="tok", command="x", env={"LEVEL": "info"}, hosts=("codex", "antigravity")),
            McpServer(name="new", command="y", hosts=("codex",)),
        ),
    )
    merged, updated = merge_into(existing, mirrored)
    assert [resource_id(r) for r in merged.resources] == ["mcp:tok", "mcp:other", "mcp:new"]
    tok = merged.resources[0]
    assert isinstance(tok, McpServer)
    assert tok.command == "x"
    assert tok.env == {"LEVEL": "info"}
    assert tok.hosts == ("antigravity", "codex")
    assert updated == ("mcp:tok",)


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        (None, ("codex",), None),
        (("antigravity",), None, None),
        (("antigravity", "cline"), ("cline", "codex"), ("antigravity", "cline", "codex")),
    ],
)
def test_merge_unites_the_hosts_of_a_replaced_resource(
    before: tuple[str, ...] | None, after: tuple[str, ...] | None, expected: tuple[str, ...] | None
) -> None:
    existing = Vibe(owner="user", resources=(McpServer(name="tok", command="mine", hosts=before),))
    mirrored = Vibe(owner="user", resources=(McpServer(name="tok", command="x", hosts=after),))
    merged, _ = merge_into(existing, mirrored)
    assert merged.resources[0].hosts == expected


def test_merge_does_not_report_an_unchanged_resource() -> None:
    server = McpServer(name="tok", command="x", env={"LEVEL": "info"}, hosts=("codex",))
    existing = Vibe(owner="me", resources=(server,))
    merged, updated = merge_into(existing, Vibe(owner="user", resources=(server,)))
    assert merged == existing
    assert updated == ()


def test_merge_into_nothing_returns_the_mirrored_vibe() -> None:
    mirrored = Vibe(owner="user", resources=(McpServer(name="tok", command="x"),))
    assert merge_into(None, mirrored) == (mirrored, ())


def test_literal_secrets_that_cannot_become_references_are_reported(tmp_path: Path) -> None:
    world = World([FAKE])
    config = world.home / ".fake" / "config.jsonc"
    config.parent.mkdir(parents=True)
    servers = {
        "a": {"command": "srv", "args": ["--token", "s3cr3t", "--api-key=${KEY}"]},
        "db": {"command": "srv", "env": {"DATABASE_URL": "postgres://u:pw@db/x"}},
        "web": {"command": "srv", "args": ["https://h/p?api_key=abc"]},
    }
    config.write_text(json.dumps({"servers": servers}))
    result = _mirror(world)
    a, db, _ = result.vibe.resources
    assert isinstance(a, McpServer) and a.args == ("--token", "s3cr3t", "--api-key=${KEY}")
    assert isinstance(db, McpServer) and db.env["DATABASE_URL"] == EnvRef("DATABASE_URL")
    assert result.warnings == (
        "mcp:a: args[1] holds a literal secret; the vibe file keeps it as written",
        "mcp:web: args[0] holds a literal secret; the vibe file keeps it as written",
    )
    assert not any("s3cr3t" in warning or "abc" in warning for warning in result.warnings)


def test_the_password_after_a_short_option_of_the_command_is_reported() -> None:
    server = McpServer(name="db", command="redis-cli", args=("-h", "db", "-a", "hunter2"))
    assert literal_secrets(server) == ["mcp:db: args[3] holds a literal secret; the vibe file keeps it as written"]


def test_a_secret_value_with_spaces_is_reported() -> None:
    server = McpServer(name="m", command="docker", args=("run", "-e", "AUTHORIZATION=Bearer hunter2hunter2", "img"))
    assert literal_secrets(server) == ["mcp:m: args[2] holds a literal secret; the vibe file keeps it as written"]


def test_a_url_with_credentials_is_reported() -> None:
    server = McpServer(name="web", url="https://u:pw@x.invalid/mcp")
    assert literal_secrets(server) == ["mcp:web: url holds a literal secret; the vibe file keeps it as written"]
