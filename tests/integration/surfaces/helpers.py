from __future__ import annotations

import os
from pathlib import Path

VIBE = """
[[mcp]]
name = "demo"
command = "demo-server"
args = ["--flag"]
env = { TOKEN = { env = "TOKEN" }, LEVEL = "info" }
hosts = ["codex"]

[[instructions]]
id = "policy"
content = "Be kind."
hosts = ["codex"]
"""


def home() -> Path:
    return Path(os.environ["HOME"])


def vibe_path() -> Path:
    return Path(os.environ["SETMYVIBE_CONFIG_DIR"]) / "setmyvibe.toml"


def write_vibe(text: str = VIBE) -> Path:
    path = vibe_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def make_codex_configurable() -> None:
    (home() / ".codex").mkdir(parents=True, exist_ok=True)
