from __future__ import annotations

from pathlib import Path

from setmyvibe.contracts import Setting
from tests.fakes.home import HostContract
from tests.fakes.host import FAKE


class TestFakeContract(HostContract):
    host = FAKE
    fixtures = Path(__file__).resolve().parents[2] / "fixtures" / "fake" / "1"
    typed_settings = (Setting(key="fake.tags", value=["x", "y"]),)
