"""People read the product name as SetMyVibe. The command, the package, and every other machine name stay setmyvibe."""

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
# Code spans, link targets, tags, and addresses hold machine names.
CODE = re.compile(r"`[^`]*`|\]\([^)]*\)|<[^>]*>|https?://\S+")
NAME = re.compile(r"(?<![\w/.@-])(?:setmyvibe|Setmyvibe|SETMYVIBE)(?![\w/@=-]|[.:]\w)")
PAGES = [
    *(ROOT / name for name in ("README.md", "CHANGELOG.md", "CONTRIBUTING.md", "SECURITY.md")),
    *sorted((ROOT / ".docsdoc/templates").rglob("*.mdx")),
    *sorted((ROOT / "docs/guide").rglob("*.md")),
]


def _prose(text: str) -> list[tuple[int, str]]:
    """The lines that people read as text: no code block, and only the title and the description of the frontmatter."""
    found: list[tuple[int, str]] = []
    lines = text.splitlines()
    frontmatter, fence = bool(lines) and lines[0] == "---", False
    for number, line in enumerate(lines, 1):
        if frontmatter:
            frontmatter = number == 1 or line != "---"
            if not re.match(r"\s*(title|description):", line):
                continue
        elif line.lstrip().startswith("```"):
            fence = not fence
            continue
        elif fence:
            _, _, line = line.partition("# ")
        found.append((number, CODE.sub(" ", line)))
    return found


def _messages(path: Path) -> list[tuple[int, str]]:
    """The string literals of a module that are sentences. Docstrings count only in the modules that publish them."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    published = path.name in {"cli.py", "stack.py"} or path.parent.name == "setmyvibe" and path.name == "__init__.py"
    docstrings = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}
    return [
        (node.lineno, CODE.sub(" ", node.value))
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and " " in node.value.strip()
        and (published or id(node) not in docstrings)
    ]


def _wrong(path: Path, lines: list[tuple[int, str]]) -> list[str]:
    # 'setmyvibe recover' in quotes is a command.
    return [
        f"{path.relative_to(ROOT)}:{number}" for number, line in lines if NAME.search(re.sub(r"'[^']*'", " ", line))
    ]


@pytest.mark.parametrize("path", PAGES, ids=lambda path: path.relative_to(ROOT).as_posix())
def test_pages_write_the_product_name(path: Path) -> None:
    assert _wrong(path, _prose(path.read_text(encoding="utf-8"))) == []


def test_messages_write_the_product_name() -> None:
    modules = sorted((ROOT / "src/setmyvibe").rglob("*.py"))
    assert len(modules) > 20
    assert [found for path in modules for found in _wrong(path, _messages(path))] == []


def test_the_text_of_the_banner_writes_the_product_name() -> None:
    banner = (ROOT / "docs/assets/setmyvibe-banner.svg").read_text(encoding="utf-8")
    assert banner.count("SetMyVibe: configure every coding agent, all at once") == 2
