"""The guards that keep work files out of the repository and untrusted code out of the workflows."""

from __future__ import annotations

import importlib.util
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))

_spec = importlib.util.spec_from_file_location("check_repository_tree", ROOT / "scripts" / "check_repository_tree.py")
assert _spec is not None and _spec.loader is not None
tree = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tree)
# Read at import, before the autouse fixture of tests/conftest.py takes git off PATH.
GIT = shutil.which("git")


@pytest.mark.parametrize(
    "path",
    [
        "CLAUDE.md",
        "src/setmyvibe/CLAUDE.md",
        "PLAN-next.md",
        "docs/plans/next.md",
        ".claude/settings.json",
        "WORKLOG.md",
        "src/setmyvibe/state.sqlite3",
        "notes.txt",
        "tools/publish.py",
    ],
)
def test_the_tree_guard_refuses_work_files(path: str) -> None:
    assert tree.find_problems([path])


def test_the_tree_guard_accepts_product_files_and_fixtures() -> None:
    accepted = ["AGENTS.md", "src/setmyvibe/app.py", "tests/fixtures/claude/2.1.346/project/CLAUDE.md"]
    assert tree.find_problems(accepted) == []


@pytest.mark.parametrize("arguments", [[], ["--staged"]])
def test_the_tree_guard_script_fails_on_a_staged_work_file(
    arguments: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert GIT is not None
    monkeypatch.setenv("PATH", str(Path(GIT).parent))

    def check() -> int:
        script = str(ROOT / "scripts" / "check_repository_tree.py")
        return subprocess.run([sys.executable, script, *arguments], cwd=tmp_path, capture_output=True).returncode

    subprocess.run(["git", "init", "--quiet"], cwd=tmp_path, check=True)
    assert check() == 0
    (tmp_path / "CLAUDE.md").write_text("notes\n", encoding="utf-8")
    subprocess.run(["git", "add", "CLAUDE.md"], cwd=tmp_path, check=True)
    assert check() == 1


def test_every_action_is_pinned_to_a_commit() -> None:
    uses = [line for path in WORKFLOWS for line in re.findall(r"uses: (\S+)", path.read_text(encoding="utf-8"))]
    assert uses
    assert [u for u in uses if not u.startswith("./") and not re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", u)] == []


def test_the_local_ci_covers_the_python_versions_of_the_workflow() -> None:
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    local = re.search(r"^PYTHONS \?= (.+)$", makefile, re.MULTILINE)
    assert local is not None
    assert sorted(local[1].split()) == sorted(set(re.findall(r'"(3\.\d+)"', workflow)))


def test_a_release_waits_for_every_check() -> None:
    release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "uses: ./.github/workflows/ci.yml" in release
    assert "needs: ci" in release and "needs: build" in release
