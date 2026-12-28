from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from stackemic.core.errors.types import StackemicError

from setmyvibe.contracts import VibeDocument
from tests.integration.surfaces.helpers import home, make_codex_configurable, vibe_path, write_vibe


@contextmanager
def raises_code(code: str) -> Iterator[None]:
    """The Python projection raises the Stackemic error; its code is the stable setmyvibe error code."""
    with pytest.raises(StackemicError) as info:
        yield
    assert info.value.code == code


CONFIG = ".codex/config.toml"
CLAUDE_JSON = {"mcpServers": {"tok": {"type": "stdio", "command": "srv", "env": {"TOKEN": "s3cr3t"}}}}


def _digest(payload: dict[str, Any]) -> str:
    return str(payload["plan_digest"])


def test_apply_without_expect_writes_nothing(configuration: Any) -> None:
    make_codex_configurable()
    write_vibe()
    preview = configuration.apply()
    assert preview["applied"] is False
    assert not (home() / CONFIG).exists()


def test_apply_with_the_digest_writes_once(configuration: Any) -> None:
    make_codex_configurable()
    write_vibe()
    first = configuration.apply(expect=_digest(configuration.apply()))
    assert first["applied"] is True and first["log_path"]
    assert "[mcp_servers.demo]" in (home() / CONFIG).read_text()
    again = configuration.apply()
    assert {c["status"] for c in again["changes"]} == {"keep"}  # type: ignore[attr-defined]
    before = (home() / CONFIG).read_bytes()
    second = configuration.apply(expect=_digest(again))
    assert second["applied"] is False
    assert (home() / CONFIG).read_bytes() == before


def test_apply_with_a_stale_digest_raises(configuration: Any) -> None:
    make_codex_configurable()
    write_vibe()
    digest = _digest(configuration.apply())
    config = home() / CONFIG
    config.write_text("# foreign change\n")
    with raises_code("stale_plan"):
        configuration.apply(expect=digest)
    assert config.read_text() == "# foreign change\n"


def test_apply_with_conflicts_raises(configuration: Any) -> None:
    make_codex_configurable()
    write_vibe()
    config = home() / CONFIG
    config.write_text('[mcp_servers.demo]\ncommand = "theirs"\n')
    preview = configuration.apply()
    assert preview["summary"]["conflict"] == 1  # type: ignore[index]
    with raises_code("conflict"):
        configuration.apply(expect=_digest(preview))
    assert "theirs" in config.read_text()
    taken = configuration.apply(take_over=["mcp:demo"])
    configuration.apply(take_over=["mcp:demo"], expect=_digest(taken))
    assert "demo-server" in config.read_text() and "theirs" not in config.read_text()


def test_remove_preview_then_apply_restores_bytes(configuration: Any) -> None:
    make_codex_configurable()
    config = home() / CONFIG
    config.write_text('# mine\nmodel = "gpt-5"\n')
    before = config.read_bytes()
    write_vibe()
    configuration.apply(expect=_digest(configuration.apply()))
    preview = configuration.remove(owner="user")
    assert preview["applied"] is False and config.read_bytes() != before
    done = configuration.remove(owner="user", expect=_digest(preview))
    assert done["applied"] is True and config.read_bytes() == before
    nothing = configuration.remove(owner="user", expect=_digest(done))
    assert nothing["applied"] is False and nothing["changes"] == []


def test_sync_checks_every_plan_before_writing(configuration: Any) -> None:
    make_codex_configurable()
    folder = vibe_path().parent
    folder.mkdir(parents=True, exist_ok=True)
    first = folder / "a.toml"
    first.write_text('owner = "a"\n[[mcp]]\nname = "demo"\ncommand = "demo-server"\n')
    second = folder / "b.toml"
    second.write_text('owner = "b"\n[[mcp]]\nname = "other"\ncommand = "mine"\n')
    for path in (first, second):
        configuration.apply(
            vibe_file=str(path),
            host=["codex"],
            expect=_digest(configuration.apply(vibe_file=str(path), host=["codex"])),
        )
    pi = home() / ".pi" / "agent"
    pi.mkdir(parents=True)
    (pi / "mcp.json").write_text(json.dumps({"mcpServers": {"other": {"command": "theirs"}}}))
    before = (pi / "mcp.json").read_bytes()
    preview = configuration.sync()
    assert len(preview["plans"]) == 2  # type: ignore[arg-type]
    with raises_code("conflict"):
        configuration.sync(expect=_digest(preview))
    assert (pi / "mcp.json").read_bytes() == before


def test_sync_applies_to_a_new_host(configuration: Any) -> None:
    make_codex_configurable()
    write_vibe('[[mcp]]\nname = "demo"\ncommand = "demo-server"\n')
    configuration.apply(expect=_digest(configuration.apply()))
    assert configuration.sync()["plans"] == []
    (home() / ".pi" / "agent").mkdir(parents=True)
    done = configuration.sync(expect=_digest(configuration.sync()))
    assert done["applied"] is True
    assert "demo" in (home() / ".pi" / "agent" / "mcp.json").read_text()


def test_mirror_uses_env_names(mirroring: Any) -> None:
    (home() / ".claude.json").write_text(json.dumps(CLAUDE_JSON))
    renamed = mirroring.mirror(source="claude", targets=["codex"], env_names={"tok.TOKEN": "MY_TOKEN"})
    assert renamed["env_required"] == ["MY_TOKEN"]
    assert "MY_TOKEN" in vibe_path().read_text()
    vibe_path().unlink()
    plain = mirroring.mirror(source="claude", targets=["codex"])
    assert plain["env_required"] == ["TOKEN"]


def test_unknown_kind_is_invalid_input(mirroring: Any) -> None:
    with raises_code("invalid_input"):
        mirroring.mirror(source="claude", targets=["codex"], include="nope")


def test_scope_rules(configuration: Any, tmp_path: Any) -> None:
    write_vibe()
    with raises_code("invalid_input"):
        configuration.plan(scope="user", project=str(tmp_path))


def test_mirror_without_env_names_keeps_the_default_names(mirroring: Any) -> None:
    data = {"mcpServers": {"tok": {"type": "stdio", "command": "srv", "env": {"api-key": "s3cr3t"}}}}
    (home() / ".claude.json").write_text(json.dumps(data))
    payload = mirroring.mirror(source="claude", targets=["codex"])
    assert payload["env_required"] == ["TOK_API_KEY"]


DOCUMENT = {
    "owner": "docs",
    "mcp": [{"name": "demo", "command": "demo-server", "args": ["--flag"], "env": {"TOKEN": {"env": "TOKEN"}}}],
    "instructions": [{"id": "policy", "content": "Be kind."}],
}


def test_python_projection_applies_a_vibe_document(configuration: Any) -> None:
    make_codex_configurable()
    document = VibeDocument.model_validate(DOCUMENT)
    preview = configuration.apply(vibe=document, host=["codex"])
    assert preview["applied"] is False and preview["owner"] == "docs"
    done = configuration.apply(vibe=document, host=["codex"], expect=_digest(preview))
    assert done["applied"] is True
    assert 'env_vars = ["TOKEN"]' in (home() / CONFIG).read_text()


def test_vibe_file_and_document_build_the_same_plan(configuration: Any) -> None:
    make_codex_configurable()
    vibe_path().parent.mkdir(parents=True, exist_ok=True)
    vibe_path().write_text(
        'owner = "docs"\n[[mcp]]\nname = "demo"\ncommand = "demo-server"\nargs = ["--flag"]\n'
        'env = { TOKEN = { env = "TOKEN" } }\n[[instructions]]\nid = "policy"\ncontent = "Be kind."\n'
    )
    from_file = configuration.plan(host=["codex"])
    from_document = configuration.plan(vibe=VibeDocument.model_validate(DOCUMENT), host=["codex"])
    assert _digest(from_file) == _digest(from_document)


def test_both_vibe_inputs_are_invalid_input(configuration: Any) -> None:
    write_vibe()
    with raises_code("invalid_input"):
        configuration.plan(vibe=VibeDocument.model_validate(DOCUMENT), vibe_file=str(vibe_path()))


def test_a_document_with_an_unknown_key_is_refused() -> None:
    with pytest.raises(ValueError, match="extra"):
        VibeDocument.model_validate({"owner": "x", "mpc": []})
