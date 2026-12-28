"""Download every vendored schema and rewrite its hash. Run by hand: python -m tests.conformance.update_schemas."""

from __future__ import annotations

import hashlib
import re
import urllib.request
from datetime import date

from tests.conformance.schemas import SCHEMA_DIR, SOURCES, SchemaFile

_BLOCK = re.compile(r"# BEGIN SCHEMAS\n.*?# END SCHEMAS", re.DOTALL)


def main() -> None:
    SCHEMA_DIR.mkdir(exist_ok=True)
    today = date.today().isoformat()
    files: list[SchemaFile] = []
    for name, url in SOURCES.items():
        request = urllib.request.Request(url, headers={"User-Agent": "curl/8"})  # noqa: S310
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
            data: bytes = response.read()
        (SCHEMA_DIR / f"{name}.json").write_bytes(data)
        files.append(SchemaFile(name, url, today, hashlib.sha256(data).hexdigest()))
    lines = ["# BEGIN SCHEMAS", "SCHEMAS: tuple[SchemaFile, ...] = ("]
    lines += [f"    SchemaFile({f.name!r}, {f.url!r}, {f.retrieved!r}, {f.sha256!r})," for f in files]
    lines += [")", "# END SCHEMAS"]
    target = SCHEMA_DIR.parent / "schemas.py"
    text = target.read_text(encoding="utf-8")
    target.write_text(_BLOCK.sub(lambda _: "\n".join(lines), text), encoding="utf-8")


if __name__ == "__main__":
    main()
