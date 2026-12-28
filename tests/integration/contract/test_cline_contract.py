from __future__ import annotations

from pathlib import Path

from setmyvibe.shared.engine.hosts.cline import CLINE
from tests.fakes.home import HostContract


class TestClineContract(HostContract):
    host = CLINE
    fixtures = Path(__file__).resolve().parents[2] / "fixtures" / "cline" / "docs-2026-12"
