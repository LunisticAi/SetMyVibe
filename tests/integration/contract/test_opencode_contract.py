from __future__ import annotations

from pathlib import Path

from setmyvibe.contracts import Setting
from setmyvibe.shared.engine.hosts.opencode import OPENCODE
from tests.fakes.home import HostContract


class TestOpencodeContract(HostContract):
    host = OPENCODE
    fixtures = Path(__file__).resolve().parents[2] / "fixtures" / "opencode" / "docs-2026-11"
    typed_settings = (Setting(key="opencode.instructions", value=["docs/rules.md"]),)
