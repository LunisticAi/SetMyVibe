from __future__ import annotations

from collections.abc import Mapping, Sequence
from importlib.metadata import entry_points
from typing import Literal

from setmyvibe.contracts import Env, InvalidInputError, ToolProbe
from setmyvibe.shared.engine.hosts.amp import AMP
from setmyvibe.shared.engine.hosts.antigravity import ANTIGRAVITY
from setmyvibe.shared.engine.hosts.base import Detection, Host, detect_host
from setmyvibe.shared.engine.hosts.claude import CLAUDE
from setmyvibe.shared.engine.hosts.cline import CLINE
from setmyvibe.shared.engine.hosts.codex import CODEX
from setmyvibe.shared.engine.hosts.copilot import COPILOT
from setmyvibe.shared.engine.hosts.cursor import CURSOR
from setmyvibe.shared.engine.hosts.devin import DEVIN
from setmyvibe.shared.engine.hosts.junie import JUNIE
from setmyvibe.shared.engine.hosts.kiro import KIRO
from setmyvibe.shared.engine.hosts.opencode import OPENCODE
from setmyvibe.shared.engine.hosts.pi import PI
from setmyvibe.shared.engine.hosts.zed import ZED

BUILTIN_HOSTS: tuple[Host, ...] = (
    CLAUDE,
    CODEX,
    OPENCODE,
    PI,
    CURSOR,
    COPILOT,
    ANTIGRAVITY,
    KIRO,
    DEVIN,
    CLINE,
    JUNIE,
    AMP,
    ZED,
)

HostSelection = Literal["installed", "all"] | Sequence[str]


def all_hosts() -> tuple[Host, ...]:
    hosts = list(BUILTIN_HOSTS)
    for entry in entry_points(group="setmyvibe.hosts"):
        loaded = entry.load()
        if not isinstance(loaded, Host):
            raise InvalidInputError(f"Entry point {entry.name} in setmyvibe.hosts is not a Host")
        hosts.append(loaded)
    seen: set[str] = set()
    for host in hosts:
        if host.id in seen:
            raise InvalidInputError(f"Duplicate host id: {host.id}")
        seen.add(host.id)
    return tuple(hosts)


def get_host(hosts: Sequence[Host], host_id: str) -> Host:
    for host in hosts:
        if host.id == host_id:
            return host
    known = ", ".join(h.id for h in hosts)
    raise InvalidInputError(f"Unknown host {host_id!r}. Known hosts: {known}")


def detect_hosts(hosts: Sequence[Host], env: Env, probe: ToolProbe, *, versions: bool) -> tuple[Detection, ...]:
    return tuple(detect_host(h, env, probe, versions=versions) for h in hosts)


def resolve_selection(
    selection: HostSelection, hosts: Sequence[Host], detections: Mapping[str, Detection]
) -> tuple[Host, ...]:
    if selection == "all":
        return tuple(hosts)
    if selection == "installed":
        return tuple(h for h in hosts if detections[h.id].configurable)
    if isinstance(selection, str):
        raise InvalidInputError(f"Unknown host selection {selection!r}")
    chosen = [get_host(hosts, host_id) for host_id in selection]
    order = {h.id: i for i, h in enumerate(hosts)}
    return tuple(sorted(chosen, key=lambda h: order[h.id]))
