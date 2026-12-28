from __future__ import annotations

import pytest

from setmyvibe.contracts import EnvRef, InvalidInputError


def test_valid_name() -> None:
    assert EnvRef("A_1").name == "A_1"


@pytest.mark.parametrize("name", ["1A", "A-B", ""])
def test_invalid_name(name: str) -> None:
    with pytest.raises(InvalidInputError):
        EnvRef(name)
