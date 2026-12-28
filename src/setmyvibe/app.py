"""The public Stackemic application of setmyvibe: the composition root of the installed application.

Stackemic loads this module, cli.py, and mcp.py through the stackemic.apps and stackemic.adapter-applications entry
points. Domain code never imports them.
"""

from __future__ import annotations

from stackemic import Stackemic
from stackemic.adapters.cli import TyperAdapter
from stackemic.adapters.fastmcp import FastMCPAdapter
from stackemic.databases import SQLite

from setmyvibe.contracts import ERROR_CLASSES
from setmyvibe.domains import STACKS
from setmyvibe.policies import POLICY_DEFAULTS
from setmyvibe.runtime import build_context

api = Stackemic(
    "setmyvibe",
    stacks=list(STACKS),
    database=SQLite(":memory:"),  # Stackemic needs a database; setmyvibe stores nothing in it.
    adapters=[TyperAdapter(), FastMCPAdapter()],
    ctx=build_context,
    error_mappings={cls: {"status": cls.status} for cls in ERROR_CLASSES},
    policy_defaults=POLICY_DEFAULTS,
)
app = api.app

__all__ = ["api", "app"]
