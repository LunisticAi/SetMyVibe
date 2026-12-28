"""Request context: the services and the environment of one request.

Only this module reads the process environment and the working folder. The domain receives them as values.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from pathlib import Path

from setmyvibe.contracts import Env, Services
from setmyvibe.integrations.filesystem import Filesystem
from setmyvibe.integrations.processes import Processes
from setmyvibe.integrations.skill_folders import SkillFolders


def build_services(env: Env) -> Services:
    files = Filesystem()
    return Services(files=files, processes=Processes(env), skills=SkillFolders(files))


def build_context(
    *, request: object, route: object, payload: object, app: object, request_ctx: Mapping[str, object]
) -> dict[str, object]:
    """The Stackemic context provider. The CLI passes the folder of the caller as workspace_path; MCP passes none."""
    del request, route, payload, app
    env = Env.from_mapping(os.environ, platform=sys.platform, home=Path.home(), cwd=Path.cwd())
    workspace = request_ctx.get("workspace_path")
    return {
        "services": build_services(env),
        "env": env,
        "workspace": Path(str(workspace)) if workspace else env.cwd,
    }
