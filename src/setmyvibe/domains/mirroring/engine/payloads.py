"""Schema 2 result of mirror."""

from __future__ import annotations

from collections.abc import Sequence

from setmyvibe.contracts import JsonValue
from setmyvibe.shared.engine.envelope import envelope


def mirror_payload(
    vibe_file: str,
    env_required: Sequence[str],
    updated: Sequence[str],
    skipped: Sequence[str],
    warnings: Sequence[str],
) -> dict[str, JsonValue]:
    payload = envelope("mirror")
    payload["vibe_file"] = vibe_file
    payload["env_required"] = list(env_required)
    payload["updated"] = list(updated)
    payload["skipped"] = list(skipped)
    payload["warnings"] = list(warnings)
    return payload
