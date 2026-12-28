"""Contracts of the mirroring domain."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from setmyvibe.contracts import Vibe


@dataclass(frozen=True, slots=True)
class MirrorResult:
    vibe: Vibe
    env_required: tuple[str, ...]
    skipped: tuple[str, ...]
    warnings: tuple[str, ...]


class SecretMode(StrEnum):
    ENV = "env"
    INLINE = "inline"
