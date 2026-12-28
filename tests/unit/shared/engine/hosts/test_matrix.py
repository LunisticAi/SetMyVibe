from __future__ import annotations

from setmyvibe.shared.engine.hosts.matrix import render_host_matrix
from setmyvibe.shared.engine.hosts.registry import BUILTIN_HOSTS


def _rows() -> dict[str, str]:
    return {row.split("|")[1].strip(): row for row in render_host_matrix(BUILTIN_HOSTS).splitlines()[2:]}


def test_verified_column() -> None:
    rows = _rows()
    assert rows["claude"].endswith("| agent: hook, mcp; schema: setting |")
    assert rows["zed"].endswith("| docs only |")
