from __future__ import annotations

from collections.abc import Callable, Mapping

from setmyvibe.contracts import EnvRef, Hook, InvalidInputError, JsonValue, McpServer, ScopeKind, Value
from setmyvibe.shared.engine.hosts.base import HostContext, Unsupported


def render_values(mapping: Mapping[str, Value], reference: Callable[[str], str]) -> dict[str, JsonValue]:
    return {key: reference(value.name) if isinstance(value, EnvRef) else value for key, value in mapping.items()}


def resolve_literal_values(
    mapping: Mapping[str, Value], ctx: HostContext, display_name: str
) -> tuple[dict[str, JsonValue], tuple[str, ...]]:
    """Render env or header values for hosts without environment-variable syntax.

    In user scope, an EnvRef resolves from the environment and adds a note. It blocks when the variable is unset.
    In project scope, an EnvRef always blocks: a resolved secret must never enter a file that git can track.
    """
    result: dict[str, JsonValue] = {}
    notes: list[str] = []
    for key, value in mapping.items():
        if not isinstance(value, EnvRef):
            result[key] = value
            continue
        if ctx.scope.kind is not ScopeKind.USER:
            raise Unsupported(
                f"{display_name} has no environment-variable syntax; refusing to inline {value.name} into a project file"
            )
        resolved = ctx.env.var(value.name)
        if resolved is None:
            raise Unsupported(
                f"{display_name} has no environment-variable syntax and {value.name} is not set in the environment"
            )
        result[key] = resolved
        notes.append(f"inlined {value.name} from environment ({display_name} has no environment-variable syntax)")
    return result, tuple(notes)


def dropped_note(display_name: str, field: str, why: str | None = None) -> str:
    return f"{display_name} ignores {field}" + (f" ({why})" if why else "")


def timeout_note(server: McpServer, display_name: str, why: str | None = None) -> tuple[str, ...]:
    if server.startup_timeout_seconds is None:
        return ()
    return (dropped_note(display_name, "startup_timeout_seconds", why),)


def hook_group(hook: Hook, command: str) -> JsonValue:
    inner: dict[str, JsonValue] = {"type": "command", "command": command}
    if hook.timeout_seconds is not None:
        inner["timeout"] = hook.timeout_seconds
    group: dict[str, JsonValue] = {}
    if hook.matcher is not None:
        group["matcher"] = hook.matcher
    group["hooks"] = [inner]
    return group


def env_name_if_reference(value: str, prefix: str, suffix: str) -> EnvRef | str:
    if value.startswith(prefix) and value.endswith(suffix) and len(value) > len(prefix) + len(suffix):
        name = value[len(prefix) : len(value) - len(suffix)]
        try:
            return EnvRef(name)
        except InvalidInputError:
            return value
    return value


def string_tuple(value: JsonValue) -> tuple[str, ...]:
    return tuple(str(item) for item in value) if isinstance(value, list) else ()


def string_map(value: JsonValue) -> dict[str, str]:
    return {str(k): str(v) for k, v in value.items()} if isinstance(value, dict) else {}


def reference_map(value: JsonValue, prefix: str, suffix: str) -> dict[str, EnvRef | str]:
    if not isinstance(value, dict):
        return {}
    return {str(k): env_name_if_reference(str(v), prefix, suffix) for k, v in value.items()}
