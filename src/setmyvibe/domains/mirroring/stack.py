"""The mirroring domain: copy the configuration of one agent into the vibe file for other agents.

This stack owns the vibe file that it writes. It never touches the ledger; before it reads an agent, it lets the
configuration stack finish or undo an interrupted apply.
"""

from __future__ import annotations

from typing import Any

from stackemic import POST, BaseModel, Stack

from setmyvibe.domains.configuration import Configuration
from setmyvibe.domains.mirroring.engine.payloads import mirror_payload
from setmyvibe.domains.mirroring.engine.selection import env_name_function, resource_kinds, secret_mode
from setmyvibe.domains.mirroring.operations.mirror import merge_into, mirror_vibe
from setmyvibe.shared.engine.hosts.registry import all_hosts, get_host
from setmyvibe.shared.engine.vibe_file import (
    reader_for,
    resolve_path,
    update_vibe_file,
    user_vibe_path,
    vibe_from_bytes,
)


class Mirroring(Stack(BaseModel)):
    """Copy the configuration of one agent into the vibe file."""

    @POST
    def mirror(
        self,
        source: str,
        targets: list[str],
        include: str = "mcp",
        write: str | None = None,
        env_names: dict[str, str] | None = None,
        secrets: str = "env",
    ) -> dict[str, Any]:
        """Copy the user configuration of one agent into the vibe file for other agents.

        Args:
            source: The agent to read.
            targets: An agent id or all.
            include: Comma-separated kinds: mcp, skills, instructions.
            write: The vibe file to write. Default: the user vibe file.
            env_names: Environment variable names, keyed by server.KEY.
            secrets: env moves secret values to environment references; inline keeps them in the file.
        """
        Configuration.recover(self)
        mode = secret_mode(secrets)
        env, services = self.ctx.env, self.ctx.services
        hosts = all_hosts()
        target_ids = [h.id for h in hosts if h.id != source] if "all" in targets else list(targets)
        origin = get_host(hosts, source)
        for target in target_ids:
            get_host(hosts, target)
        result = mirror_vibe(
            origin,
            tuple(target_ids),
            include=resource_kinds(include),
            env=env,
            services=services,
            name_for=env_name_function(env_names),
            secrets=mode,
            installed=Configuration._placed_skill_folders(self),
        )
        destination = resolve_path(write, base=self.ctx.workspace, home=env.home) if write else user_vibe_path(env)
        data = services.files.read_bytes(destination)
        existing = (
            None if data is None else vibe_from_bytes(data, destination, home=env.home, read=reader_for(services.files))
        )
        merged, updated = merge_into(existing, result.vibe)
        text = update_vibe_file(None if data is None else data.decode("utf-8"), existing, merged)
        # The file can hold literal secrets, so only its owner reads it.
        services.files.make_private_file(destination)
        services.files.atomic_write(destination, text.encode("utf-8"), secret=True)
        return mirror_payload(str(destination), result.env_required, updated, result.skipped, result.warnings)
