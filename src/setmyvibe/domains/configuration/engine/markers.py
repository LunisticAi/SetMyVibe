"""Ownership markers of project skill copies.

A copy that setmyvibe places at project scope holds a marker file. The marker names the owner, the skill, and the
hash of the other files of the copy. It holds no path, so a clone on another machine has the same bytes. The marker
proves ownership without the ledger of the user: a fresh clone or a moved checkout still knows which copies an owner
placed. setmyvibe trusts a marker only while the other files still have the hash it records.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import cast

MARKER_NAME = ".setmyvibe-owner"


@dataclass(frozen=True, slots=True)
class Marker:
    owner: str
    skill: str
    files: str


def marker_bytes(marker: Marker) -> bytes:
    data = {"owner": marker.owner, "skill": marker.skill, "files": marker.files}
    return (json.dumps(data, sort_keys=True, indent=2) + "\n").encode("utf-8")


def parse_marker(data: bytes) -> Marker | None:
    """The marker in data, or None when data is not a marker that setmyvibe wrote."""
    try:
        raw = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict):
        return None
    fields = cast(dict[str, object], raw)
    if set(fields) != {"owner", "skill", "files"}:
        return None
    owner, skill, files = fields["owner"], fields["skill"], fields["files"]
    if not (isinstance(owner, str) and isinstance(skill, str) and isinstance(files, str)):
        return None
    return Marker(owner=owner, skill=skill, files=files)
