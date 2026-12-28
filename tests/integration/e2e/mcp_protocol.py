"""The answers of the minimal MCP test server, shared by the stdio script and the HTTP server."""

from __future__ import annotations

from typing import Any

PROTOCOL_VERSION = "2025-06-18"
TOOL: dict[str, Any] = {
    "name": "smv_ping",
    "description": "Answer pong.",
    "inputSchema": {"type": "object", "properties": {}},
}


def answer(message: dict[str, Any]) -> dict[str, Any] | None:
    """Return the JSON-RPC reply to one request, or None for a notification."""
    if "id" not in message:
        return None
    method = message.get("method")
    if method == "initialize":
        params = message.get("params") or {}
        result: dict[str, Any] = {
            "protocolVersion": params.get("protocolVersion", PROTOCOL_VERSION),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "smv-e2e", "version": "1"},
        }
    elif method == "tools/list":
        result = {"tools": [TOOL]}
    elif method == "ping":
        result = {}
    else:
        return {"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32601, "message": f"Unknown method {method}"}}
    return {"jsonrpc": "2.0", "id": message["id"], "result": result}
