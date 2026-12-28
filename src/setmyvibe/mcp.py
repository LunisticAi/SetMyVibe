"""The native FastMCP server of setmyvibe. setmyvibe-mcp runs it in the calling process (entrypoints.py)."""

from __future__ import annotations

from setmyvibe.app import api
from setmyvibe.exposure import MCP_COMMON, MCP_EXTEND

MCP_INSTRUCTIONS = (
    "Call plan first and show its changes to the user. apply, remove, and sync write agent files only when "
    "expect equals the plan_digest of the plan that the user saw."
)

mcp = api.fastmcp.server(
    endpoints=list(MCP_COMMON),
    common=MCP_COMMON,
    extend=MCP_EXTEND,
    access="public",
    show_banner=False,
    instructions=MCP_INSTRUCTIONS,
)

__all__ = ["mcp"]
