from __future__ import annotations

from pathlib import Path

from setmyvibe.shared.engine.hosts.codex import CODEX
from tests.fakes.home import HostContract


class TestCodexContract(HostContract):
    host = CODEX
    fixtures = Path(__file__).resolve().parents[2] / "fixtures" / "codex" / "docs-2026-11"
