"""The schema 2 envelope that every result of every domain starts with."""

from __future__ import annotations

import json
from importlib import resources
from typing import cast

from setmyvibe.contracts import JsonValue

SCHEMA_VERSION = 2


def load_schema() -> dict[str, JsonValue]:
    text = resources.files("setmyvibe").joinpath("schema/v2.json").read_text(encoding="utf-8")
    return cast(dict[str, JsonValue], json.loads(text))


def envelope(command: str, *, log_path: str | None = None) -> dict[str, JsonValue]:
    return {"schema": SCHEMA_VERSION, "command": command, "log_path": log_path}
