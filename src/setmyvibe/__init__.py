"""SetMyVibe: read and change the configuration of coding agents."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from typing import Any

from setmyvibe._version import __version__

APP_NAME = "setmyvibe"


def application() -> Any:
    """The installed Stackemic application of SetMyVibe, with its CLI and MCP exports registered.

    The composition root is `setmyvibe/app.py`. Stackemic loads it, `setmyvibe/cli.py`, and `setmyvibe/mcp.py`
    through the entry points of the installed distribution.
    """
    from stackemic.runtime.application_service.app_registry import load_installed_application

    return load_installed_application(APP_NAME)


@dataclass(frozen=True, slots=True)
class Session:
    """The synchronous Python projections of the two SetMyVibe stacks, valid inside one session() block."""

    configuration: Any
    mirroring: Any


@contextmanager
def session() -> Generator[Session]:
    """Run the SetMyVibe application for synchronous code, such as a CLI or another Stackemic application.

    The application lifespan runs on its own event loop in a worker thread, so the block works with or without a
    running event loop in the caller. Each call reads HOME, PATH, and the SETMYVIBE_* variables of the process.

    An exception that leaves the block is raised as it is: the lifespan and its event loop close as after a normal
    exit, so the task group of the lifespan never receives the exception and never wraps it in an ExceptionGroup.
    """
    from anyio.from_thread import start_blocking_portal

    from setmyvibe.domains.configuration import Configuration
    from setmyvibe.domains.mirroring import Mirroring

    api = application()
    # A session is a library call, not a server, so it announces nothing.
    api.startup_report = "off"
    with ExitStack() as lifespan:
        portal = lifespan.enter_context(start_blocking_portal())
        lifespan.enter_context(portal.wrap_async_context_manager(api.app.router.lifespan_context(api.app)))
        try:
            yield Session(configuration=api.stack(Configuration), mirroring=api.stack(Mirroring))
        except BaseException:
            lifespan.close()
            raise


__all__ = ["APP_NAME", "Session", "__version__", "application", "session"]
