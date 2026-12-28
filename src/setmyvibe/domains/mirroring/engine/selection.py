"""Turn the plain arguments of mirror into resource kinds and environment variable names."""

from __future__ import annotations

from collections.abc import Callable, Mapping

from setmyvibe.contracts import InvalidInputError, ResourceKind
from setmyvibe.domains.mirroring.contracts import SecretMode


def resource_kinds(include: str) -> set[ResourceKind]:
    mapping = {"mcp": ResourceKind.MCP, "skills": ResourceKind.SKILL, "instructions": ResourceKind.INSTRUCTIONS}
    kinds: set[ResourceKind] = set()
    for part in include.split(","):
        key = part.strip()
        if key not in mapping:
            raise InvalidInputError(f"unknown kind {key!r}; use mcp, skills, instructions")
        kinds.add(mapping[key])
    return kinds


def secret_mode(secrets: str) -> SecretMode:
    try:
        return SecretMode(secrets)
    except ValueError:
        raise InvalidInputError(f"unknown secrets mode {secrets!r}; use env or inline") from None


def env_name_function(env_names: Mapping[str, str] | None) -> Callable[[str, str], str] | None:
    """The name of an environment variable for a mirrored secret; None keeps the engine default."""
    if env_names is None:
        return None

    def name_for(server: str, key: str) -> str:
        return env_names.get(f"{server}.{key}", key)

    return name_for
