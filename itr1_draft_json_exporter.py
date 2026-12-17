"""UTF-8 JSON exporter for provisional ITR-1 drafts (Sprint 4: 11-17 Dec 2026).

Exports provisional ITR-1 draft dicts to valid UTF-8 JSON while preserving None
values as JSON null and keeping all existing fields intact.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


class DraftExportError(ValueError):
    """Raised when draft export fails due to invalid data or IO errors."""


def serialize_draft_to_json(draft: dict[str, Any], indent: int = 2) -> str:
    """Serialize a provisional ITR-1 draft dict into valid UTF-8 JSON text."""
    if not isinstance(draft, dict):
        raise DraftExportError(f"Draft to export must be a dict, got {type(draft).__name__}.")
    if not isinstance(indent, int) or isinstance(indent, bool) or indent < 0:
        raise DraftExportError("indent must be a non-negative integer.")

    try:
        return json.dumps(draft, indent=indent, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise DraftExportError(f"Failed to serialize draft to JSON: {exc}") from exc


def export_draft_json(draft: dict[str, Any], output_path: str | Path, indent: int = 2) -> Path:
    """Write a provisional ITR-1 draft dict to a UTF-8 JSON file."""
    if output_path is None or str(output_path).strip() == "":
        raise DraftExportError("output_path must be a non-empty file path.")

    serialized = serialize_draft_to_json(draft, indent=indent)
    target = Path(output_path)

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(serialized + "\n", encoding="utf-8")
    except OSError as exc:
        raise DraftExportError(f"Failed to write JSON file '{target}': {exc}") from exc

    return target


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate and export a provisional ITR-1 draft as UTF-8 JSON.")
    parser.add_argument("--input", required=True, help="Path to input draft JSON file.")
    parser.add_argument("--output", required=True, help="Path to exported UTF-8 JSON file.")
    parser.add_argument("--indent", type=int, default=2, help="JSON indentation spaces (default: 2).")
    args = parser.parse_args()

    in_path = Path(args.input)
    if not in_path.exists() or not in_path.is_file():
        print(f"Export Error: Input file not found: {in_path}")
        return 2

    try:
        with in_path.open("r", encoding="utf-8") as f:
            draft_data = json.load(f)
        saved = export_draft_json(draft_data, args.output, indent=args.indent)
    except (json.JSONDecodeError, DraftExportError) as exc:
        print(f"Export Error: {exc}")
        return 2

    print(f"Exported provisional ITR-1 draft to: {saved}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
