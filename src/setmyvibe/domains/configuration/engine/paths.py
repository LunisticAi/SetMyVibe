from __future__ import annotations

import os
from pathlib import Path

from setmyvibe.contracts import PathEscapeError


def ensure_inside(root: Path, path: Path) -> Path:
    """Check that path is inside root as written: a symbolic link inside root is part of the user's setup."""
    lexical_root = Path(os.path.normpath(root.absolute()))
    lexical = Path(os.path.normpath(path.absolute()))
    if not lexical.is_relative_to(lexical_root):
        raise PathEscapeError(f"{path} is outside {root}")
    return path
