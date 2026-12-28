from __future__ import annotations

from pathlib import Path

from setmyvibe.shared.engine.hosts.cursor import CURSOR
from tests.fakes.home import HostContract


class TestCursorContract(HostContract):
    host = CURSOR
    fixtures = Path(__file__).resolve().parents[2] / "fixtures" / "cursor" / "docs-2026-11"
