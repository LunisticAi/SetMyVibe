from __future__ import annotations

from pathlib import Path

from setmyvibe.shared.engine.hosts.copilot import COPILOT
from tests.fakes.home import HostContract


class TestCopilotContract(HostContract):
    host = COPILOT
    fixtures = Path(__file__).resolve().parents[2] / "fixtures" / "copilot" / "docs-2026-11"
