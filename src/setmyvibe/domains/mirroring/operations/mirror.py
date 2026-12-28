from __future__ import annotations

import re
from collections.abc import Callable, Collection, Sequence
from dataclasses import replace
from typing import cast

from setmyvibe.contracts import (
    ENV_NAME_RE,
    USER,
    CodecError,
    Env,
    EnvRef,
    Instructions,
    InvalidInputError,
    JsonValue,
    Location,
    McpServer,
    Resource,
    ResourceKind,
    Services,
    Skill,
    Strategy,
    Value,
    Vibe,
    resource_id,
)
from setmyvibe.domains.mirroring.contracts import MirrorResult, SecretMode
from setmyvibe.shared.engine.codecs import codec_for
from setmyvibe.shared.engine.codecs.markdown import MarkdownDocument
from setmyvibe.shared.engine.hashing import Missing
from setmyvibe.shared.engine.hosts.base import Host, HostContext
from setmyvibe.shared.engine.hosts.handlers.instructions import MarkdownInstructions
from setmyvibe.shared.engine.hosts.handlers.mcp_cli import McpViaCli
from setmyvibe.shared.engine.hosts.handlers.mcp_file import McpInFile
from setmyvibe.shared.engine.hosts.handlers.scoped import ScopedHandler
from setmyvibe.shared.engine.hosts.handlers.skills import SkillFolders
from setmyvibe.shared.engine.secrets import looks_secret, redact_args, redact_url


def _sanitize(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", text).upper()


def _convert(
    server: McpServer, name_for: Callable[[str, str], str] | None, targets: tuple[str, ...], secrets: SecretMode
) -> McpServer:
    def env_name(key: str) -> str:
        if name_for is not None:
            chosen = name_for(server.name, key)
            return chosen if ENV_NAME_RE.fullmatch(chosen) else _sanitize(chosen)
        return key if ENV_NAME_RE.fullmatch(key) else _sanitize(f"{server.name}_{key}")

    def env_value(key: str, value: Value) -> Value:
        if isinstance(value, EnvRef) or secrets is SecretMode.INLINE:
            return value
        # A URL can hold a password under a name that says nothing.
        if not looks_secret(key, value) and redact_url(value) == value:
            return value
        return EnvRef(env_name(key))

    def header_value(key: str, value: Value) -> Value:
        if isinstance(value, EnvRef) or secrets is SecretMode.INLINE:
            return value
        return EnvRef(_sanitize(f"{server.name}_{key}"))

    env: dict[str, Value] = {k: env_value(k, v) for k, v in server.env.items()}
    headers: dict[str, Value] = {k: header_value(k, v) for k, v in server.headers.items()}
    return McpServer(
        name=server.name,
        command=server.command,
        args=server.args,
        cwd=server.cwd,
        env=env,
        url=server.url,
        headers=headers,
        transport=server.transport,
        startup_timeout_seconds=server.startup_timeout_seconds,
        enabled=server.enabled,
        host_options={},
        hosts=targets,
    )


def literal_secrets(server: McpServer) -> list[str]:
    """Warnings for the secrets that no environment reference can replace: in the arguments and in the URL."""
    # The command says what a short option means.
    shown = redact_args([server.command or "", *server.args])[1:]
    places = [
        f"args[{index}]" for index, (arg, hidden) in enumerate(zip(server.args, shown, strict=True)) if arg != hidden
    ]
    if server.url is not None and redact_url(server.url) != server.url:
        places.append("url")
    return [f"mcp:{server.name}: {place} holds a literal secret; the vibe file keeps it as written" for place in places]


def mirror_vibe(
    source: Host,
    targets: Sequence[str],
    *,
    include: Collection[ResourceKind],
    env: Env,
    services: Services,
    name_for: Callable[[str, str], str] | None = None,
    secrets: SecretMode = SecretMode.ENV,
    installed: Collection[str] = (),
) -> MirrorResult:
    """Read the user configuration of the source agent as a vibe for the target agents.

    installed holds the location keys of the skill folders that setmyvibe placed: mirror skips them.
    """
    ctx = HostContext(host=source, env=env, scope=USER, owner="user", root=source.root(env), probe=services.processes)
    resources: list[Resource] = []
    skipped: list[str] = []
    warnings: list[str] = []
    target_ids = tuple(targets)
    if ResourceKind.MCP in include:
        handler = source.mcp.for_context(ctx) if isinstance(source.mcp, ScopedHandler) else source.mcp
        if isinstance(handler, (McpInFile, McpViaCli)):
            path, selector = handler.listing(ctx)
            data = services.files.read_bytes(path)
            if data is not None:
                try:
                    document = codec_for(path)(data)
                except CodecError as exc:
                    raise InvalidInputError(f"{path} does not parse: {exc}") from exc
                if not isinstance(document, MarkdownDocument):
                    listing = document.get(selector)
                    if not isinstance(listing, Missing) and isinstance(listing, dict):
                        for name, raw in listing.items():
                            decoded = handler.decode(name, cast(JsonValue, raw))
                            if isinstance(decoded, McpServer):
                                server = _convert(decoded, name_for, target_ids, secrets)
                                warnings.extend(literal_secrets(server))
                                resources.append(server)
                            else:
                                skipped.append(f"mcp:{name} (cannot decode {name})")
    if ResourceKind.SKILL in include and isinstance(source.skills, SkillFolders):
        root = source.skills.write_root(ctx)
        if root.is_dir():
            for folder in sorted(root.iterdir()):
                if folder.is_symlink() and not folder.exists():
                    skipped.append(f"skill:{folder.name} (dangling link)")
                elif (folder / "SKILL.md").exists():
                    if Location(strategy=Strategy.TREE, path=folder).key() in installed:
                        skipped.append(f"skill:{folder.name} (installed by SetMyVibe)")
                        continue
                    target = services.files.link_target(folder)
                    if target is not None and target.is_relative_to(env.skill_store_dir()):
                        skipped.append(f"skill:{folder.name} (installed by SetMyVibe)")
                        continue
                    try:
                        services.files.tree_files(target or folder)
                    except InvalidInputError as exc:
                        skipped.append(f"skill:{folder.name} ({exc})")
                        continue
                    resources.append(Skill(id=folder.name, source=target or folder, hosts=target_ids))
    if ResourceKind.INSTRUCTIONS in include and isinstance(source.instructions, MarkdownInstructions):
        path_md = source.instructions.path(ctx)
        data_md = services.files.read_bytes(path_md) if path_md is not None else None
        if data_md is not None:
            try:
                content = data_md.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise InvalidInputError(f"{path_md} is not UTF-8 text") from exc
            resources.append(Instructions(id=f"from-{source.id}", content=content, hosts=target_ids))
    vibe = Vibe(owner="user", resources=tuple(resources))
    required = sorted(
        {
            v.name
            for r in resources
            if isinstance(r, McpServer)
            for v in (*r.env.values(), *r.headers.values())
            if isinstance(v, EnvRef)
        }
    )
    return MirrorResult(vibe=vibe, env_required=tuple(required), skipped=tuple(skipped), warnings=tuple(warnings))


def _united_hosts(before: tuple[str, ...] | None, after: tuple[str, ...] | None) -> tuple[str, ...] | None:
    if before is None or after is None:
        return None
    return tuple(dict.fromkeys((*before, *after)))


def merge_into(existing: Vibe | None, mirrored: Vibe) -> tuple[Vibe, tuple[str, ...]]:
    """Merge a mirrored vibe into the vibe file content.

    A resource whose id is already in the file is replaced in place by the mirrored one, so a mirror repairs
    an entry that an earlier mirror wrote. The replaced resource keeps the hosts of the file entry and adds the
    mirrored ones. Returns the merged vibe and the ids of the resources that changed.
    """
    if existing is None:
        return mirrored, ()
    incoming = {resource_id(r): r for r in mirrored.resources}
    resources: list[Resource] = []
    updated: list[str] = []
    for resource in existing.resources:
        rid = resource_id(resource)
        replacement = incoming.pop(rid, None)
        if replacement is None:
            resources.append(resource)
            continue
        merged = replace(replacement, hosts=_united_hosts(resource.hosts, replacement.hosts))
        if merged != resource:
            updated.append(rid)
        resources.append(merged)
    resources.extend(incoming.values())
    return Vibe(owner=existing.owner, resources=tuple(resources)), tuple(updated)
