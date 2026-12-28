"""Real services and the real environment for tests. Only tests read os.environ; the engine never does."""

from __future__ import annotations

import os
import sys
from collections.abc import Sequence
from pathlib import Path

from setmyvibe.contracts import (
    ApplyError,
    CliSpec,
    Completed,
    Env,
    FilesystemPort,
    JsonValue,
    Services,
    SkillFolderPort,
    ToolProbe,
    TreeSpec,
    TreeState,
)
from setmyvibe.integrations.filesystem import Filesystem
from setmyvibe.integrations.processes import Processes
from setmyvibe.integrations.skill_folders import SkillFolders


def account_home() -> Path | None:
    """The home folder of the account, whatever HOME says; None where the system has no such record."""
    try:
        import pwd
    except ImportError:
        return None
    return Path(pwd.getpwuid(os.getuid()).pw_dir)


def current_env() -> Env:
    """The environment of the running test. The real home is refused: a test helper writes agent files."""
    home = Path.home()
    if home == account_home():
        raise RuntimeError(f"HOME is the real home folder {home}: set it to a temporary folder first")
    return Env.from_mapping(os.environ, platform=sys.platform, home=home, cwd=Path.cwd())


def real_services(env: Env | None = None) -> Services:
    files = Filesystem()
    return Services(files=files, processes=Processes(env or current_env()), skills=SkillFolders(files))


class ProbedProcesses:
    """Tool discovery from a fake probe; real process execution."""

    def __init__(self, probe: ToolProbe, real: Processes) -> None:
        self._probe = probe
        self._real = real

    def which(self, name: str) -> Path | None:
        return self._probe.which(name)

    def running(self, name: str) -> bool:
        return self._probe.running(name)

    def exists(self, path: Path) -> bool:
        return self._probe.exists(path)

    def version(self, executable: Path, args: tuple[str, ...]) -> str | None:
        return self._probe.version(executable, args)

    def run(self, argv: Sequence[str], *, timeout: float = 30, cwd: Path | None = None) -> Completed:
        return self._real.run(argv, timeout=timeout, cwd=cwd)

    def run_cli(self, spec: CliSpec, *, timeout: float = 30) -> None:
        self._real.run_cli(spec, timeout=timeout)


def probed_services(env: Env, probe: ToolProbe) -> Services:
    files = Filesystem()
    return Services(files=files, processes=ProbedProcesses(probe, Processes(env)), skills=SkillFolders(files))


class FailingSkills:
    """Skill folders whose placement fails, to test the rollback of an apply."""

    def __init__(self, real: SkillFolderPort, message: str = "injected tree failure") -> None:
        self._real = real
        self._message = message

    def observe(self, dest: Path, store: Path | None = None) -> TreeState:
        return self._real.observe(dest, store)

    def place(self, dest: Path, spec: TreeSpec) -> dict[str, JsonValue]:
        raise ApplyError(self._message)

    def remove(self, dest: Path, hints: dict[str, JsonValue]) -> None:
        self._real.remove(dest, hints)

    def restore(self, dest: Path, backup: Path | None, hints: dict[str, JsonValue]) -> None:
        self._real.restore(dest, backup, hints)

    def remove_store(self, store: Path) -> None:
        self._real.remove_store(store)


class NoSymlinkFilesystem(Filesystem):
    """A filesystem on which no folder can hold a symbolic link."""

    def can_symlink(self, folder: Path) -> bool:
        return False


def services_with(
    env: Env,
    *,
    probe: ToolProbe | None = None,
    files: FilesystemPort | None = None,
    failing_skills: bool = False,
) -> Services:
    used_files = files or Filesystem()
    real = Processes(env)
    processes = ProbedProcesses(probe, real) if probe is not None else real
    skills: SkillFolderPort = SkillFolders(used_files)
    if failing_skills:
        skills = FailingSkills(skills)
    return Services(files=used_files, processes=processes, skills=skills)
