from __future__ import annotations

from pathlib import Path

from setmyvibe.contracts import Env, Services
from setmyvibe.shared.engine.hashing import content_hash


class StatePaths:
    def __init__(self, env: Env) -> None:
        self._windows = env.os == "windows"
        self.root = env.state_dir()
        self.ledger = self.root / "ledger.json"
        self.locks = self.root / "locks"
        self.journal = self.root / "journal"
        self.backups = self.root / "backups"
        self.logs = self.root / "logs"

    def ensure(self, services: Services) -> None:
        for folder in (self.root, self.locks, self.journal, self.backups, self.logs):
            if self._windows:
                folder.mkdir(parents=True, exist_ok=True)
            else:
                services.files.make_private_dirs(folder)

    def host_lock_path(self, root: Path) -> Path:
        return self.locks / f"{content_hash(root.as_posix())[:16]}.lock"

    @property
    def ledger_lock_path(self) -> Path:
        return self.locks / "ledger.lock"


def lock_timeout(env: Env) -> float:
    return float(env.var("SETMYVIBE_LOCK_TIMEOUT") or 10)
