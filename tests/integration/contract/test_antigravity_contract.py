from __future__ import annotations

from pathlib import Path

from setmyvibe.shared.engine.hosts.antigravity import ANTIGRAVITY
from tests.fakes.home import HostContract


class TestAntigravityContract(HostContract):
    host = ANTIGRAVITY
    fixtures = Path(__file__).resolve().parents[2] / "fixtures" / "antigravity" / "docs-2026-12"
