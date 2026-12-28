from __future__ import annotations

from pathlib import Path


class FakeProbe:
    def __init__(
        self,
        executables: set[str] | None = None,
        running: set[str] | None = None,
        existing: set[Path] | None = None,
    ) -> None:
        self.executables = executables or set()
        self.running_names = running or set()
        self.existing = existing or set()

    def which(self, name: str) -> Path | None:
        return Path("/fake/bin") / name if name in self.executables else None

    def running(self, name: str) -> bool:
        return name in self.running_names

    def exists(self, path: Path) -> bool:
        return path in self.existing or path.exists()

    def version(self, executable: Path, args: tuple[str, ...]) -> str | None:
        return None
