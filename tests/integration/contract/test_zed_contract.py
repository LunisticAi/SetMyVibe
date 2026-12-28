from __future__ import annotations

from pathlib import Path

from setmyvibe.shared.engine.hosts.zed import ZED
from tests.fakes.home import HostContract


class TestZedContract(HostContract):
    host = ZED
    fixtures = Path(__file__).resolve().parents[2] / "fixtures" / "zed" / "docs-2026-12"
