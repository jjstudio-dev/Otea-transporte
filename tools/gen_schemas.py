"""Genera packages/schemas/<nombre>.schema.json desde dash_core.schemas.

Uso: python tasks.py schemas. tests/test_ingest.py comprueba que los ficheros publicados coinciden.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "packages" / "schemas"


def render(name: str) -> str:
    from dash_core.schemas import json_schema
    return json.dumps(json_schema(name), ensure_ascii=False, indent=1, sort_keys=True) + "\n"


def main() -> int:
    from dash_core.schemas import SCHEMAS
    OUT.mkdir(parents=True, exist_ok=True)
    for name in SCHEMAS:
        (OUT / f"{name}.schema.json").write_text(render(name), encoding="utf-8", newline="\n")
        print(f"escrito packages/schemas/{name}.schema.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
