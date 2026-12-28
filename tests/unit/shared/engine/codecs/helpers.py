from __future__ import annotations

from pathlib import Path

DATA = Path(__file__).parent / "data"


def fixture_files(kind: str) -> list[Path]:
    return sorted(p for p in (DATA / kind).iterdir() if p.is_file())


def fixture_ids(kind: str) -> list[str]:
    return [p.name for p in fixture_files(kind)]
