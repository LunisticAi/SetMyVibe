from __future__ import annotations

from contextlib import ExitStack
from typing import Literal

from setmyvibe.contracts import Env, JournalPendingError, Services, SetmyvibeError
from setmyvibe.domains.configuration.contracts import PendingJournal, RecoveryReport
from setmyvibe.domains.configuration.operations.journal import (
    Journal,
    JournalState,
    delete_journal,
    list_journals,
    load_journal,
    read_progress,
)
from setmyvibe.domains.configuration.operations.ledger import Ledger, ledger_lock
from setmyvibe.domains.configuration.operations.rollback import RollbackConflict, rollback_mutations
from setmyvibe.domains.configuration.operations.state import StatePaths, lock_timeout

Blocking = Literal["all", "none"] | str
"""Which journals that cannot be recovered raise JournalPendingError: all of them, none, or those of one scope key."""


def _blocks(scope: str, blocking: Blocking) -> bool:
    if blocking == "all":
        return True
    if blocking == "none":
        return False
    return scope in ("", blocking)


def _roll_forward(paths: StatePaths, journal: Journal, services: Services) -> None:
    """Write the ledger of a verified journal. Only the records and vibes of its scope change."""
    after = Ledger.from_json(journal.ledger_after, source=f"journal {journal.operation_id}")
    current = Ledger.load(paths)  # a damaged ledger raises, so nothing is written over it
    if not journal.scope:
        after.save(paths, services)
        return
    records = (
        *(r for r in current.records if r.scope != journal.scope),
        *(r for r in after.records if r.scope == journal.scope),
    )
    vibes = {k: v for k, v in current.vibes.items() if v.scope != journal.scope}
    vibes.update({k: v for k, v in after.vibes.items() if v.scope == journal.scope})
    Ledger(records=records, vibes=vibes).save(paths, services)


def recover_all(*, env: Env, services: Services, blocking: Blocking = "all") -> RecoveryReport:
    """Finish or undo every interrupted apply.

    A verified journal rolls forward; any other journal rolls back. A journal that cannot be recovered stays on disk.
    It raises JournalPendingError when blocking selects it: an operation on one project is not blocked by a journal
    of another project. The report lists the journals that stay.
    """
    paths = StatePaths(env)
    if not list_journals(paths):
        return RecoveryReport()
    paths.ensure(services)
    done: list[tuple[str, Literal["rolled-back", "rolled-forward"]]] = []
    pending: list[PendingJournal] = []
    timeout = lock_timeout(env)
    with ledger_lock(paths, env, services):
        for op_id in list_journals(paths):
            folder = paths.journal / op_id
            try:
                journal = load_journal(paths, op_id)
            except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
                # The scope is unknown, so the journal belongs to every scope.
                if _blocks("", blocking):
                    raise JournalPendingError(
                        f"The journal {folder} cannot be recovered: it does not load ({type(exc).__name__}: {exc}). "
                        "Check the agent files by hand, then delete the journal folder."
                    ) from exc
                pending.append(PendingJournal(op_id, "", "unreadable", folder))
                continue
            with ExitStack() as stack:
                for root in sorted(journal.host_roots, key=lambda p: p.as_posix()):
                    stack.enter_context(services.files.lock(paths.host_lock_path(root), timeout=timeout))
                try:
                    if journal.state is JournalState.VERIFIED:
                        _roll_forward(paths, journal, services)
                    else:
                        rollback_mutations(journal, read_progress(paths, op_id), services)
                except (RollbackConflict, SetmyvibeError, OSError) as exc:
                    if _blocks(journal.scope, blocking):
                        raise JournalPendingError(
                            f"The journal {folder} cannot be recovered: {exc}. "
                            "Fix the file by hand, then delete the journal folder."
                        ) from exc
                    pending.append(PendingJournal(op_id, journal.scope, journal.state.value, folder))
                    continue
                delete_journal(paths, op_id)
                done.append((op_id, "rolled-forward" if journal.state is JournalState.VERIFIED else "rolled-back"))
    return RecoveryReport(recovered=tuple(done), pending=tuple(pending))
