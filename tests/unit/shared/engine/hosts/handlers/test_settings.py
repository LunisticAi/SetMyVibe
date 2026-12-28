from __future__ import annotations

from pathlib import Path

import pytest

from setmyvibe.contracts import InvalidInputError, JsonValue, MergeRule, Operation, RawSetting, Setting
from setmyvibe.shared.engine.hosts.base import Unsupported
from setmyvibe.shared.engine.hosts.handlers.settings import RAW_SETTINGS, TypedSetting, TypedSettings
from tests.fakes.ctx import make_ctx
from tests.fakes.host import FAKE


def test_list_add_one_target_per_item(tmp_path: Path) -> None:
    targets = FAKE.settings.targets(Setting(key="fake.tags", value=["a", "b"]), make_ctx(FAKE, tmp_path))
    assert [t.value for t in targets] == ["a", "b"]
    assert {t.operation for t in targets} == {Operation.LIST_ADD}
    assert targets[0].location.selector == ("tags",)


def test_map_set_one_target_per_key(tmp_path: Path) -> None:
    ctx = make_ctx(FAKE, tmp_path)
    handler = TypedSettings({"fake.env": TypedSetting(file_alias="config", selector=("env",), merge=MergeRule.MAP_SET)})
    targets = handler.targets(Setting(key="fake.env", value={"A": "1", "B": "2"}), ctx)
    assert [(t.location.selector, t.value, t.operation) for t in targets] == [
        (("env", "A"), "1", Operation.SET),
        (("env", "B"), "2", Operation.SET),
    ]


def test_set_target(tmp_path: Path) -> None:
    ctx = make_ctx(FAKE, tmp_path)
    handler = TypedSettings({"fake.model": TypedSetting(file_alias="config", selector=("model",), merge=MergeRule.SET)})
    (target,) = handler.targets(Setting(key="fake.model", value="x"), ctx)
    assert target.operation is Operation.SET and target.value == "x"


def test_unknown_key_blocked(tmp_path: Path) -> None:
    ctx = make_ctx(FAKE, tmp_path)
    setting = Setting(key="fake.nope", value=1)
    assert not FAKE.settings.supports(setting, ctx).ok
    with pytest.raises(Unsupported, match="no typed setting fake.nope"):
        FAKE.settings.targets(setting, ctx)


def test_validate_rejects_bad_value(tmp_path: Path) -> None:
    def must_be_list(value: JsonValue) -> None:
        if not isinstance(value, list):
            raise InvalidInputError("fake.tags must be a list")

    handler = TypedSettings(
        {
            "fake.tags": TypedSetting(
                file_alias="config", selector=("tags",), merge=MergeRule.LIST_ADD, validate=must_be_list
            )
        }
    )
    with pytest.raises(InvalidInputError):
        handler.targets(Setting(key="fake.tags", value="a"), make_ctx(FAKE, tmp_path))


def test_raw_unknown_alias_blocked(tmp_path: Path) -> None:
    ctx = make_ctx(FAKE, tmp_path)
    raw = RawSetting(host="fake", file="nope", selector=("a",), value=1)
    assert not RAW_SETTINGS.supports(raw, ctx).ok
    with pytest.raises(Unsupported, match="no file alias nope"):
        RAW_SETTINGS.targets(raw, ctx)


def test_raw_note(tmp_path: Path) -> None:
    ctx = make_ctx(FAKE, tmp_path)
    raw = RawSetting(host="fake", file="config", selector=("model",), value="x")
    (target,) = RAW_SETTINGS.targets(raw, ctx)
    assert target.notes == ("raw setting",) and target.location.path.name == "config.jsonc"
