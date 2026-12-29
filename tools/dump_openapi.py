"""Dump the FastAPI app's OpenAPI to a file. Lets the frontend codegen
work without a running backend.

Usage:
    uv run python tools/dump_openapi.py [output_path]
        (default: frontend/src/types/openapi.json)
"""
from __future__ import annotations
import json
import sys
from pathlib import Path

# Make src/ importable without an install
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from kanban_backend.main import app   # noqa: E402  — after sys.path tweak


def main() -> None:
    out = (
        Path(sys.argv[1])
        if len(sys.argv) > 1
        else ROOT / "frontend" / "src" / "types" / "openapi.json"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(app.openapi(), indent=2) + "\n")
    print(f"wrote {out} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
