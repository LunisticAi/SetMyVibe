from __future__ import annotations

from typing import Literal

from setmyvibe.contracts import Operation, Services, record_store
from setmyvibe.domains.configuration.contracts import StatusRow
from setmyvibe.domains.configuration.operations.ledger import Ledger
from setmyvibe.domains.configuration.operations.observe import observe_location


def owner_status(owner: str, ledger: Ledger, *, services: Services) -> tuple[StatusRow, ...]:
    rows: list[StatusRow] = []
    for record in ledger.for_owner(owner):
        observed = observe_location(
            record.location(),
            Operation(record.operation),
            record.hints.get("item"),
            services=services,
            store=record_store(record.hints),
        )
        state: Literal["ok", "drift", "missing", "conflict"]
        if observed.error is not None:
            state = "drift"
        elif not observed.present:
            state = "missing"
        elif observed.hash == record.content_hash:
            state = "ok"
        elif any(
            r.owner != owner and r.content_hash != record.content_hash
            for r in ledger.at_location(record.location_key())
        ):
            state = "conflict"
        else:
            state = "drift"
        rows.append(StatusRow(record.host_ids, record.scope, record.resource_id, state, record.path))
    return tuple(rows)
