from __future__ import annotations

import hashlib

import pytest
from jsonschema.validators import validator_for

from tests.conformance.schemas import SCHEMA_DIR, SCHEMAS, SOURCES, SchemaFile, load


def test_every_vendored_schema_has_its_license_notice() -> None:
    notice = (SCHEMA_DIR / "NOTICE.md").read_text(encoding="utf-8")
    for name, url in SOURCES.items():
        assert f"{name}.json" in notice, name
        assert url in notice, name


def test_every_source_is_vendored() -> None:
    assert {s.name for s in SCHEMAS} == set(SOURCES)


@pytest.mark.parametrize("schema_file", SCHEMAS, ids=lambda s: s.name)
def test_each_schema_file_matches_its_hash(schema_file: SchemaFile) -> None:
    data = (SCHEMA_DIR / f"{schema_file.name}.json").read_bytes()
    assert hashlib.sha256(data).hexdigest() == schema_file.sha256


@pytest.mark.parametrize("schema_file", SCHEMAS, ids=lambda s: s.name)
def test_each_schema_is_a_valid_schema(schema_file: SchemaFile) -> None:
    schema = load(schema_file.name)
    validator_for(schema).check_schema(schema)
