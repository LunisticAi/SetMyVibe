from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from setmyvibe.contracts import Services
from setmyvibe.domains.configuration.operations.state import StatePaths


class OperationLog:
    def __init__(self, paths: StatePaths, operation_id: str, services: Services) -> None:
        self._paths = paths
        self._operation_id = operation_id
        self._services = services

    @property
    def path(self) -> Path:
        return self._paths.logs / f"{self._operation_id}.log"

    def _write(self, level: str, message: str) -> None:
        self._paths.ensure(self._services)
        stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        # The log names files of the user, so only the user reads it.
        self.path.touch(mode=0o600)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(f"{stamp} {level} {message}\n")

    def info(self, message: str) -> None:
        self._write("INFO", message)

    def error(self, message: str) -> None:
        self._write("ERROR", message)
