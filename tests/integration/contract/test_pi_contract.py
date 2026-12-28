from __future__ import annotations

from pathlib import Path

from setmyvibe.shared.engine.hosts.pi import PI
from tests.fakes.home import HostContract


class TestPiContract(HostContract):
    host = PI
    fixtures = Path(__file__).resolve().parents[2] / "fixtures" / "pi" / "1.5.2"
