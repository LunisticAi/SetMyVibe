from __future__ import annotations

from pathlib import Path

from setmyvibe.shared.engine.hosts.kiro import KIRO
from tests.fakes.home import HostContract


class TestKiroContract(HostContract):
    host = KIRO
    fixtures = Path(__file__).resolve().parents[2] / "fixtures" / "kiro" / "docs-2026-12"
