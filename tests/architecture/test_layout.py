"""The canonical Stackemic layout: ownership, dependency direction, and the projection files."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from setmyvibe.domains import STACKS

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "setmyvibe"
DOMAINS = SRC / "domains"
SHARED = SRC / "shared"
ROOT_FILES = {
    "__init__.py", "_version.py", "runtime.py", "policies.py", "exposure.py", "entrypoints.py", "contracts.py",
    "py.typed", "schema", "domains", "shared", "integrations", "AGENTS.md",
    "app.py", "cli.py", "mcp.py",
}  # fmt: skip
INTERFACE_FILES = ("app.py", "cli.py", "mcp.py")
PROJECTION_FILES = {"__init__.py", "entrypoints.py", *INTERFACE_FILES}
FRAMEWORKS = ("stackemic", "typer", "fastmcp")


def _source_entries(folder: Path) -> list[Path]:
    """The entries of a folder, without __pycache__ and without folders that hold only __pycache__ folders."""

    def bytecode_only(path: Path) -> bool:
        files = [p for p in path.rglob("*") if p.is_file()]
        return bool(files) and all("__pycache__" in p.relative_to(path).parts for p in files)

    return sorted(p for p in folder.iterdir() if p.name != "__pycache__" and not (p.is_dir() and bytecode_only(p)))


def _modules(folder: Path) -> list[Path]:
    return sorted(p for p in folder.rglob("*.py"))


def _imports(path: Path) -> list[str]:
    names: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.append(node.module)
        elif isinstance(node, ast.Import):
            names.extend(a.name for a in node.names)
    return names


def _uses_process_globals(path: Path) -> list[str]:
    found: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and node.value.id == "os" and node.attr in ("environ", "getenv"):
                found.append("os." + node.attr)
            if isinstance(node.value, ast.Name) and node.value.id == "Path" and node.attr in ("cwd", "home"):
                found.append("Path." + node.attr)
    return found


def test_source_entries_skip_bytecode_only_folders(tmp_path: Path) -> None:
    # A checkout keeps the __pycache__ folders of modules that moved away; they are not source.
    pkg = tmp_path / "pkg"
    (pkg / "moved" / "__pycache__").mkdir(parents=True)
    (pkg / "moved" / "__pycache__" / "old.cpython-314.pyc").write_bytes(b"")
    (pkg / "__pycache__").mkdir()
    (pkg / "real").mkdir()
    (pkg / "real" / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "empty").mkdir()
    (pkg / "module.py").write_text("", encoding="utf-8")
    assert {p.name for p in _source_entries(pkg)} == {"real", "empty", "module.py"}


def test_agent_guidance_has_one_file_name() -> None:
    # AGENTS.md is the only guidance file. The fixtures hold the CLAUDE.md files that the Claude Code host reads.
    config = json.loads((ROOT / ".docsdoc.json").read_text(encoding="utf-8"))
    assert config["outputs"]["codebase"] == ["AGENTS.md"]
    folders = (ROOT / "src", ROOT / "scripts", ROOT / "docs", ROOT / "tests")
    found = [ROOT / "CLAUDE.md", *(p for folder in folders for p in folder.rglob("CLAUDE.md"))]
    fixtures = ROOT / "tests" / "fixtures"
    assert [p.relative_to(ROOT).as_posix() for p in found if p.exists() and not p.is_relative_to(fixtures)] == []


def test_root_package_holds_only_root_files() -> None:
    names = {p.name for p in _source_entries(SRC)}
    assert names <= ROOT_FILES
    assert {"runtime.py", "policies.py", "exposure.py", "entrypoints.py"} <= names
    assert set(INTERFACE_FILES) <= names


def test_the_project_root_holds_no_interface_module() -> None:
    assert not [name for name in INTERFACE_FILES if (ROOT / name).exists()]


def test_every_domain_has_one_stack() -> None:
    packages = [p for p in _source_entries(DOMAINS) if p.is_dir()]
    stacks: set[str] = set()
    for package in packages:
        assert (package / "stack.py").is_file(), package.name
        assert (package / "contracts.py").is_file(), package.name
        tree = ast.parse((package / "stack.py").read_text(encoding="utf-8"))
        stacks.update(n.name for n in tree.body if isinstance(n, ast.ClassDef) and not n.name.startswith("_"))
    assert {cls.__name__ for cls in STACKS} == stacks


def test_engine_is_pure() -> None:
    violations: list[str] = []
    for path in [*_modules(DOMAINS), *_modules(SHARED)]:
        if path.is_relative_to(DOMAINS) and "engine" not in path.relative_to(DOMAINS).parts:
            continue
        for name in _imports(path):
            root = name.split(".")[0]
            if (
                root in FRAMEWORKS
                or root == "subprocess"
                or name.startswith(("setmyvibe.integrations", "setmyvibe.runtime"))
            ):
                violations.append(f"{path.name}: imports {name}")
            if ".operations" in name:
                violations.append(f"{path.name}: imports {name}")
        violations.extend(f"{path.name}: uses {use}" for use in _uses_process_globals(path))
    assert violations == []


def test_operations_take_services() -> None:
    violations: list[str] = []
    for path in _modules(DOMAINS):
        if "operations" not in path.relative_to(DOMAINS).parts:
            continue
        for name in _imports(path):
            root = name.split(".")[0]
            if root in FRAMEWORKS or root == "subprocess" or name.startswith("setmyvibe.integrations"):
                violations.append(f"{path.name}: imports {name}")
        violations.extend(f"{path.name}: uses {use}" for use in _uses_process_globals(path))
    assert violations == []


def test_frameworks_only_in_projection_files() -> None:
    allowed = PROJECTION_FILES | {f"domains/{p.name}/stack.py" for p in _source_entries(DOMAINS) if p.is_dir()}
    violations: list[str] = []
    for path in _modules(SRC):
        relative = path.relative_to(SRC).as_posix()
        for name in _imports(path):
            root = name.split(".")[0]
            if root == "click":
                violations.append(f"{relative}: click is not a dependency")
            elif root in FRAMEWORKS and relative not in allowed:
                violations.append(f"{relative}: only projection files may import {root}")
    assert violations == []


def test_only_the_runtime_reads_the_process() -> None:
    violations = [
        f"{p.relative_to(SRC)}: {use}"
        for p in _modules(SRC)
        if p.name != "runtime.py" and p.relative_to(SRC).as_posix() != "integrations/filesystem.py"
        for use in _uses_process_globals(p)
    ]
    assert violations == []


def _called_names(tree: ast.AST) -> set[str]:
    return {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}


def test_app_is_the_composition_root() -> None:
    tree = ast.parse((SRC / "app.py").read_text(encoding="utf-8"))
    assert "Stackemic" in _called_names(tree)
    assigned = {t.id for n in tree.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
    assert {"api", "app"} <= assigned


def test_cli_and_mcp_export_from_the_app_api() -> None:
    for name in ("cli.py", "mcp.py"):
        tree = ast.parse((SRC / name).read_text(encoding="utf-8"))
        from_app = [
            a.name for n in tree.body if isinstance(n, ast.ImportFrom) and n.module == "setmyvibe.app" for a in n.names
        ]
        assert from_app == ["api"], name
        assert "Stackemic" not in _called_names(tree), name


def test_only_the_interface_modules_import_the_app() -> None:
    """Domain code never imports the interface modules; Stackemic loads them through the entry points."""
    interfaces = {f"setmyvibe.{name.removesuffix('.py')}" for name in INTERFACE_FILES}
    violations = [
        f"{p.relative_to(SRC)}: imports {name}"
        for p in _modules(SRC)
        for name in _imports(p)
        if name in interfaces and not (p.name in ("cli.py", "mcp.py") and p.parent == SRC and name == "setmyvibe.app")
    ]
    assert violations == []


def test_stack_endpoints_are_not_forwarders() -> None:
    forwarders: list[str] = []
    stacks = [
        n
        for path in DOMAINS.glob("*/stack.py")
        for n in ast.parse(path.read_text(encoding="utf-8")).body
        if isinstance(n, ast.ClassDef)
    ]
    for node in (member for stack in stacks for member in stack.body):
        if not isinstance(node, ast.FunctionDef) or node.name.startswith("_"):
            continue
        body = [s for s in node.body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))]
        if len(body) == 1 and isinstance(body[0], ast.Return) and isinstance(body[0].value, ast.Call):
            call = body[0].value
            if (
                isinstance(call.func, ast.Attribute)
                and isinstance(call.func.value, ast.Attribute)
                and getattr(call.func.value.value, "attr", "") == "ctx"
            ):
                forwarders.append(node.name)
    assert forwarders == []


def test_only_a_stack_reaches_a_sibling_domain() -> None:
    """Nested modules never import another domain; shared support never imports a domain."""
    violations: list[str] = []
    for domain in (p for p in _source_entries(DOMAINS) if p.is_dir()):
        for path in _modules(domain):
            if path.name == "stack.py" and path.parent == domain:
                continue
            for name in _imports(path):
                if name.startswith("setmyvibe.domains.") and name.split(".")[2] != domain.name:
                    violations.append(f"{path.relative_to(SRC)}: imports {name}")
    for path in _modules(SHARED):
        violations.extend(
            f"{path.relative_to(SRC)}: imports {n}" for n in _imports(path) if n.startswith("setmyvibe.domains")
        )
    assert violations == []


def test_each_domain_owns_its_endpoints() -> None:
    from setmyvibe.exposure import COMMON

    owners = {selector.split(".")[0] for selector in COMMON}
    assert owners == {cls.__name__ for cls in STACKS}
