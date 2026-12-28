"""The endpoints that the CLI and the MCP server publish. Selectors only, never handlers."""

from __future__ import annotations

from typing import Any

CONFIGURATION_COMMANDS = (
    "hosts",
    "skill_folders",
    "plan",
    "render",
    "apply",
    "status",
    "doctor",
    "remove",
    "recover",
    "sync",
)
MIRRORING_COMMANDS = ("mirror",)
COMMANDS = (*CONFIGURATION_COMMANDS, *MIRRORING_COMMANDS)
COMMON: dict[str, Any] = {
    **{f"Configuration.{name}": {"name": name} for name in CONFIGURATION_COMMANDS},
    **{f"Mirroring.{name}": {"name": name} for name in MIRRORING_COMMANDS},
}
# render returns values as written, so it is for the person and their program, not for an agent over MCP.
MCP_COMMANDS = tuple(name for name in COMMANDS if name != "render")
# These delete or replace what agent files and skill folders hold, so a client asks its user first.
MCP_DESTRUCTIVE = ("apply", "remove", "recover", "sync")
MCP_COMMON: dict[str, Any] = {selector: spec for selector, spec in COMMON.items() if spec["name"] in MCP_COMMANDS}
MCP_EXTEND: dict[str, Any] = {
    selector: {"annotations": {"destructiveHint": True}}
    for selector, spec in MCP_COMMON.items()
    if spec["name"] in MCP_DESTRUCTIVE
}
