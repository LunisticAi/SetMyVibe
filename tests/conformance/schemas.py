"""Official JSON schemas of the agents, vendored for offline validation. Run update_schemas.py to refresh them."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import referencing
from referencing.jsonschema import DRAFT7

from setmyvibe.contracts import ResourceKind
from setmyvibe.shared.engine.hosts.base import HostContext
from setmyvibe.shared.engine.hosts.claude import CLAUDE
from setmyvibe.shared.engine.hosts.claude import _settings_file as claude_settings  # pyright: ignore[reportPrivateUsage]
from setmyvibe.shared.engine.hosts.codex import CODEX
from setmyvibe.shared.engine.hosts.codex import _config as codex_config  # pyright: ignore[reportPrivateUsage]
from setmyvibe.shared.engine.hosts.codex import _hooks_file as codex_hooks  # pyright: ignore[reportPrivateUsage]
from setmyvibe.shared.engine.hosts.codex import _skills as codex_skills  # pyright: ignore[reportPrivateUsage]
from setmyvibe.shared.engine.hosts.opencode import OPENCODE
from setmyvibe.shared.engine.hosts.opencode import config_file as opencode_config

SCHEMA_DIR = Path(__file__).with_name("schemas")
MODELS_DEV_URL = "https://models.dev/model-schema.json"


@dataclass(frozen=True)
class SchemaFile:
    name: str
    url: str
    retrieved: str
    sha256: str


# BEGIN SCHEMAS
SCHEMAS: tuple[SchemaFile, ...] = (
    SchemaFile(
        "claude-code-settings",
        "https://www.schemastore.org/claude-code-settings.json",
        "2026-12-16",
        "1fb7d5722628b31c608ca5c2f86a43ffb092cfee32a9b873bfa780c6e0b8693d",
    ),
    SchemaFile(
        "codex-config",
        "https://developers.openai.com/codex/config-schema.json",
        "2026-12-16",
        "83cd1b248e191bb1238a42f930af1e1ccd69d0172e2c72f2cdf66d529dd1997b",
    ),
    SchemaFile(
        "codex-hooks",
        "https://www.schemastore.org/codex-hooks.json",
        "2026-12-16",
        "3833ef241453facf45f941caff9e246d74eb8c85d7796d2e099dbebb8fe8ed37",
    ),
    SchemaFile(
        "codex-skill-metadata",
        "https://www.schemastore.org/codex-skill-metadata.json",
        "2026-12-16",
        "512803fcf05ff56d00109a1e885088718a13f682bb8fb08ff3e45058040bf406",
    ),
    SchemaFile(
        "opencode-config",
        "https://opencode.ai/config.json",
        "2026-12-16",
        "1372b0293daf384d91025e4830b71e5a09bda75b912f78da738eb8b71dc17085",
    ),
    SchemaFile(
        "models-dev-model",
        "https://models.dev/model-schema.json",
        "2026-12-16",
        "d788ca92941cf23b408b7732615573a56dbd52ae6baea484cf1782358a0405bc",
    ),
)
# END SCHEMAS

SOURCES: dict[str, str] = {
    "claude-code-settings": "https://www.schemastore.org/claude-code-settings.json",
    "codex-config": "https://developers.openai.com/codex/config-schema.json",
    "codex-hooks": "https://www.schemastore.org/codex-hooks.json",
    "codex-skill-metadata": "https://www.schemastore.org/codex-skill-metadata.json",
    "opencode-config": "https://opencode.ai/config.json",
    "models-dev-model": MODELS_DEV_URL,
}


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((SCHEMA_DIR / f"{name}.json").read_text(encoding="utf-8"))
    return data


def registry() -> referencing.Registry[Any]:
    """Every vendored schema under its source url, so that a remote $ref resolves with no network."""
    resources = []
    for name, url in SOURCES.items():
        schema = load(name)
        resource = referencing.Resource.from_contents(schema, default_specification=DRAFT7)
        resources.append((url, resource))
    return referencing.Registry().with_resources(resources)


def _codex_sidecars(ctx: HostContext) -> list[Path]:
    return sorted(codex_skills(ctx).glob("*/agents/openai.yaml"))


@dataclass(frozen=True)
class Target:
    """One file that setmyvibe writes for a host, and the official schema it must satisfy."""

    host_id: str
    kind: ResourceKind
    schema: str
    codec: Literal["json", "jsonc", "toml", "yaml"]
    paths: Callable[[HostContext], list[Path]]
    scopes: tuple[str, ...] = ("user", "project")


TARGETS: tuple[Target, ...] = (
    Target(
        CLAUDE.id,
        ResourceKind.SETTING,
        "claude-code-settings",
        "json",
        lambda c: [claude_settings(c)],
        ("user", "project", "local"),
    ),
    Target(CODEX.id, ResourceKind.HOOK, "codex-hooks", "json", lambda c: [codex_hooks(c)]),
    Target(CODEX.id, ResourceKind.MCP, "codex-config", "toml", lambda c: [codex_config(c)]),
    Target(CODEX.id, ResourceKind.SKILL, "codex-skill-metadata", "yaml", _codex_sidecars),
    Target(OPENCODE.id, ResourceKind.SETTING, "opencode-config", "jsonc", lambda c: [opencode_config(c)]),
)
