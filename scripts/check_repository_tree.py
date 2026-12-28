"""Refuse files that do not belong to the product, such as plans, worklogs, and caches.

Without an option, the check reads each tracked file. With ``--staged``, it reads only the files
that the next commit adds. It uses the standard library only.
"""

from __future__ import annotations

import re
import subprocess
import sys

# A new root entry needs its name here: a list of allowed names also stops the clutter that nobody thought of.
ALLOWED_ROOT = frozenset(
    {
        ".docsdoc",
        ".docsdoc.json",
        ".githooks",
        ".github",
        ".gitattributes",
        ".gitignore",
        ".gitleaks.toml",
        "AGENTS.md",
        "CHANGELOG.md",
        "CONTRIBUTING.md",
        "LICENSE",
        "Makefile",
        "README.md",
        "SECURITY.md",
        "docs",
        "pyproject.toml",
        "scripts",
        "src",
        "tests",
        "uv.lock",
    }
)
WORK_FOLDERS = frozenset(
    {
        ".claude",
        ".codetheplan",
        ".codex",
        ".cursor",
        ".ds_store",
        ".gemini",
        ".opencode",
        ".superpowers",
        ".windsurf",
        ".worklogs",
        "__pycache__",
        "node_modules",
        "plans",
        "thoughts",
        "worklogs",
    }
)
"""Names in lower case. The check compares each part of a path, also the last one."""
WORK_DOCUMENT = re.compile(
    r"(?i:(?:^|[-_.])worklogs?(?:[-_.].*)?\.(?:md|mdx|txt)$)|^(?:PLAN|REVIEW|HANDOFF)[-_.].*(?:md|mdx|txt)$"
)
CACHE_FILE = re.compile(r"\.(?:pyc|log|orig|rej|bak|swp|sqlite3?|db|db-wal|db-shm)$", re.IGNORECASE)
SKIPPED = ("tests/fixtures/",)
"""Folders whose file names are data."""

HELP = (
    "Keep plans, worklogs, notes, caches, and tool output outside the repository.\n"
    "If a file is part of the product, add its root name to this check."
)


def find_problems(paths: list[str]) -> list[str]:
    """Return one line for each path that does not belong to the product."""
    problems = []
    for path in paths:
        if path.startswith(SKIPPED):
            continue
        parts = path.split("/")
        work_folder = next((part for part in parts if part.lower() in WORK_FOLDERS), None)
        if work_folder is not None:
            problems.append(f"{path}: {work_folder} holds work files or a cache")
        elif parts[-1].lower() == "claude.md":
            problems.append(f"{path}: agent guidance belongs in AGENTS.md")
        elif WORK_DOCUMENT.search(parts[-1]):
            problems.append(f"{path}: this is a work document")
        elif CACHE_FILE.search(parts[-1]):
            problems.append(f"{path}: this is a cache, a log, or a database")
        elif parts[0] not in ALLOWED_ROOT:
            problems.append(f"{path}: {parts[0]} is not in the list of root names")
    return problems


def _paths(*, staged: bool) -> list[str]:
    command = (
        ["git", "diff", "--cached", "--no-renames", "--diff-filter=A", "--name-only", "-z"]
        if staged
        else ["git", "ls-files", "--full-name", "-z"]
    )
    root = subprocess.run(["git", "rev-parse", "--show-toplevel"], check=True, capture_output=True, text=True).stdout
    output = subprocess.run(command, check=True, capture_output=True, cwd=root.removesuffix("\n")).stdout
    return [path for path in output.decode("utf-8", "surrogateescape").split("\0") if path]


def main(arguments: list[str]) -> int:
    if arguments == ["--print-root"]:
        print("\n".join(f'        "{name}",' for name in sorted({p.split("/")[0] for p in _paths(staged=False)})))
        return 0
    if arguments not in ([], ["--staged"]):
        print("Usage: check_repository_tree.py [--staged | --print-root]", file=sys.stderr)
        return 2
    problems = find_problems(_paths(staged=bool(arguments)))
    if not problems:
        return 0
    print("These files do not belong in the repository:", file=sys.stderr)
    for problem in problems:
        print(f"  {problem.encode('utf-8', 'backslashreplace').decode()}", file=sys.stderr)
    print(HELP, file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
