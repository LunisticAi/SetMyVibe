from __future__ import annotations

import pytest

from setmyvibe.contracts import Services
from tests.fakes.services import real_services


@pytest.fixture
def services(isolated_environment: None) -> Services:
    """Real services on the temporary home of the test."""
    return real_services()
