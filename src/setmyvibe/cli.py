"""The native Typer application of SetMyVibe. The `setmyvibe` console script is the Stackemic CLI launcher."""

from __future__ import annotations

from typing import Any

from setmyvibe._version import __version__
from setmyvibe.app import api
from setmyvibe.exposure import COMMON

CLI_EXTEND: dict[str, Any] = {
    "Mirroring.mirror": {"arguments": {"source": {"flags": ["--from"]}, "targets": {"flags": ["--to"]}}},
    "Configuration.plan": {"arguments": {"vibe_file": {"flags": ["--vibe-file"]}}},
    "Configuration.apply": {"arguments": {"vibe_file": {"flags": ["--vibe-file"]}}},
}


def version() -> dict[str, str]:
    """Print the SetMyVibe version."""
    return {"version": __version__}


cli = api.typer.application(
    endpoints=list(COMMON),
    common=COMMON,
    extend=CLI_EXTEND,
    commands={"version": version},
    help="Read and change the configuration of coding agents.",
)

__all__ = ["cli"]
