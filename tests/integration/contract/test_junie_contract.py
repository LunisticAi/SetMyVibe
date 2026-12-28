from __future__ import annotations

from pathlib import Path

from setmyvibe.shared.engine.hosts.junie import JUNIE
from tests.fakes.home import HostContract


class TestJunieContract(HostContract):
    host = JUNIE
    fixtures = Path(__file__).resolve().parents[2] / "fixtures" / "junie" / "docs-2026-12"
