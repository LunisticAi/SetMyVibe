"""App-wide policy defaults. setmyvibe runs for the local user, in a terminal or over stdio, so it asks for no login."""

from __future__ import annotations

from typing import Any

POLICY_DEFAULTS: dict[str, Any] = {"auth": {"enabled": False, "required": False}}
