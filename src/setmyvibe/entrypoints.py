"""The setmyvibe-mcp console entry point: the native FastMCP server in the calling process.

The installed Stackemic MCP launcher runs each tool in the shared runtime, with the environment of the process that
started the runtime. setmyvibe tools must read HOME, PATH, and the SETMYVIBE_* variables of the agent that starts the
server, so setmyvibe-mcp runs the native server of setmyvibe/mcp.py in its own process (native FastMCP mode). The
setmyvibe console script is the Stackemic CLI launcher, which gives each command the environment of its caller.
"""

from __future__ import annotations

from typing import Any

from setmyvibe import application


def native_export(interface: str) -> Any:
    """The native object that an interface module exports: `cli` (Typer) or `mcp` (FastMCP)."""
    exports = application().adapter_application_exports
    return next(export.target for export in exports if export.interface_name == interface)


def serve() -> None:
    native_export("mcp").run()
