from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from stackemic.tooling.testing.helpers import LifespanTestClient

from setmyvibe import application
from setmyvibe.domains.configuration import Configuration
from setmyvibe.domains.mirroring import Mirroring

api = application()


@pytest.fixture
def lifespan() -> Iterator[None]:
    """The application lifespan, which the Python projection needs."""
    with LifespanTestClient(api.app):
        yield


@pytest.fixture
def configuration(lifespan: None) -> Any:
    """The Python projection of the configuration stack: api.stack(Configuration)."""
    del lifespan
    return api.stack(Configuration)


@pytest.fixture
def mirroring(lifespan: None) -> Any:
    """The Python projection of the mirroring stack: api.stack(Mirroring)."""
    del lifespan
    return api.stack(Mirroring)


@pytest.fixture
def runtime_root(tmp_path: Path) -> Iterator[Path]:
    """A private Stackemic runtime root for the installed console script; the runtime stops after the test."""
    root = tmp_path / "stackemic-runtime"
    root.mkdir()
    root.chmod(0o700)
    yield root
    stackemic = shutil.which("stackemic", path=str(Path(sys.executable).parent))
    assert stackemic is not None, "the stackemic console script is not installed"
    subprocess.run(
        [stackemic, "runtime", "stop", "setmyvibe"],
        env={**os.environ, "STACKEMIC_ISOLATED_RUNTIME_ROOT": str(root)},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
