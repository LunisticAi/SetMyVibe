from __future__ import annotations

import pytest

from setmyvibe import contracts as errors


@pytest.mark.parametrize(
    ("cls", "code", "status"),
    [
        (errors.SetmyvibeError, "setmyvibe_error", 422),
        (errors.InvalidInputError, "invalid_input", 422),
        (errors.PathEscapeError, "path_escape", 422),
        (errors.CodecError, "codec_error", 422),
        (errors.ConflictError, "conflict", 409),
        (errors.PlanStaleError, "stale_plan", 409),
        (errors.BlockedError, "blocked", 423),
        (errors.JournalPendingError, "journal_pending", 423),
        (errors.LockTimeoutError, "lock_timeout", 423),
        (errors.ApplyError, "apply_failed", 424),
        (errors.RollbackError, "rollback_failed", 424),
        (errors.HostCommandError, "host_command_failed", 424),
    ],
)
def test_codes_and_statuses(cls: type[errors.SetmyvibeError], code: str, status: int) -> None:
    assert cls.code == code
    assert cls.status == status
    assert cls.status < 500


def test_error_classes_are_complete() -> None:
    declared = {c for c in vars(errors).values() if isinstance(c, type) and issubclass(c, errors.SetmyvibeError)}
    assert set(errors.ERROR_CLASSES) == declared
    assert len({c.code for c in errors.ERROR_CLASSES}) == 12


def test_message_is_the_text() -> None:
    assert errors.ConflictError("x").message == "x"


def test_hierarchy() -> None:
    assert issubclass(errors.PlanStaleError, errors.ConflictError)
    assert issubclass(errors.RollbackError, errors.ApplyError)
    assert issubclass(errors.HostCommandError, errors.ApplyError)
    assert issubclass(errors.PathEscapeError, errors.InvalidInputError)
    assert issubclass(errors.CodecError, errors.InvalidInputError)
    assert issubclass(errors.JournalPendingError, errors.BlockedError)
    assert issubclass(errors.LockTimeoutError, errors.BlockedError)
