from __future__ import annotations

from pathlib import Path

from setmyvibe.shared.engine.hosts.amp import AMP
from tests.fakes.home import HostContract


class TestAmpContract(HostContract):
    host = AMP
    fixtures = Path(__file__).resolve().parents[2] / "fixtures" / "amp" / "docs-2026-12"
