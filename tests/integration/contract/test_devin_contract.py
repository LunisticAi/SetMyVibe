from __future__ import annotations

from pathlib import Path

from setmyvibe.shared.engine.hosts.devin import DEVIN
from tests.fakes.home import HostContract


class TestDevinContract(HostContract):
    host = DEVIN
    fixtures = Path(__file__).resolve().parents[2] / "fixtures" / "devin" / "docs-2026-12"
